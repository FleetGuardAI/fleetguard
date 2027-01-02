import 'dart:async';

import 'package:connectivity_plus/connectivity_plus.dart';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:url_launcher/url_launcher.dart';

import '../../../../core/network/api_client.dart';
import '../../../../core/services/auth_service.dart';
import '../../../../core/services/location_service.dart';
import '../../../../core/services/notification_service.dart';
import '../../../../core/services/permission_service.dart';
import '../../../../core/services/websocket_service.dart';
import '../../../../core/storage/secure_storage.dart';
import '../../../../core/utils/logger.dart';
import '../../../../core/widgets/vahan_widgets.dart';
import '../../../../l10n/driver_strings.dart';
import '../../../../services/sync_service.dart';
import '../../../../theme/sc1_theme.dart';
import '../../../documents/presentation/providers/documents_provider.dart';
import '../../../expense/presentation/providers/expense_provider.dart';
import '../../../notifications/data/notification_repository.dart';
import '../../../trip/data/trip_repository.dart';
import '../../../wallet/presentation/providers/wallet_provider.dart';
import '../providers/dashboard_providers.dart';

class DashboardScreen extends ConsumerStatefulWidget {
  const DashboardScreen({
    super.key,
    this.onUploadOdometer,
    this.onLogDieselBill,
    this.onLogCashExpense,
    this.onPauseResumeTrip,
    this.onCompleteTrip,
    this.onStartTrip,
    this.onCallOwner,
    this.onHelpSupport,
    this.onSos,
    this.enableBackgroundServices = true,
  });

  final VoidCallback? onUploadOdometer;
  final VoidCallback? onLogDieselBill;
  final VoidCallback? onLogCashExpense;
  final Future<void> Function(int tripId, bool isPaused)? onPauseResumeTrip;
  final Future<void> Function(int tripId)? onCompleteTrip;
  final Future<void> Function(int? nextTripId)? onStartTrip;
  final Future<void> Function(String phone)? onCallOwner;
  final VoidCallback? onHelpSupport;
  final VoidCallback? onSos;
  final bool enableBackgroundServices;

  @override
  ConsumerState<DashboardScreen> createState() => _DashboardScreenState();
}

class _DashboardScreenState extends ConsumerState<DashboardScreen> {
  final GlobalKey<ScaffoldState> _scaffoldKey = GlobalKey<ScaffoldState>();

  bool _gpsTracking = false;
  bool _tripActionBusy = false;
  bool _completingBusy = false;
  StreamSubscription<List<ConnectivityResult>>? _connectivitySubscription;
  WebSocketService? _wsService;
  StreamSubscription<Map<String, dynamic>>? _wsSubscription;

  @override
  void initState() {
    super.initState();
    _gpsTracking = LocationService.isTracking;

    if (widget.enableBackgroundServices) {
      _wsService = ref.read(webSocketServiceProvider);
      _initBackgroundServices();
    }
  }

  void _initBackgroundServices() {
    WidgetsBinding.instance.addPostFrameCallback((_) async {
      if (!mounted) return;
      try {
        final dio = ref.read(apiClientProvider).dio;
        if (!kIsWeb) {
          NotificationService.registerFcmToken(dio);
        }
        await _wsService?.connect();
        _wsSubscription = _wsService?.messages.listen((msg) {
          if (!mounted) return;
          final eventType = (msg['event'] ?? msg['type'] ?? '')
              .toString()
              .toLowerCase();
          final title = (msg['title'] ?? 'Fleet Update').toString();
          final body = (msg['message'] ?? msg['description'] ?? '').toString();
          if (title.isNotEmpty && body.isNotEmpty && eventType != 'pong') {
            NotificationService.show(
              title: title,
              body: body,
              type: eventType.contains('expense')
                  ? 'expense'
                  : (eventType.contains('emergency') ? 'emergency' : 'general'),
              data: msg,
              channelId:
                  eventType.contains('expense') ? 'expenses' : 'general',
            );
          }
          if (eventType.contains('expense')) {
            ref.invalidate(driverExpensesProvider);
            ref.invalidate(walletSummaryProvider);
          }
          if (eventType.contains('document')) {
            ref.invalidate(documentsProvider);
            ref.invalidate(assignedVehicleProvider);
          }
          if (eventType.contains('trip') || eventType.contains('route')) {
            ref.invalidate(todayTripsProvider);
            ref.invalidate(tripHistoryProvider);
          }
          if (eventType.contains('breakdown') ||
              eventType.contains('maintenance')) {
            ref.invalidate(assignedVehicleProvider);
          }
          ref.invalidate(notificationsProvider);
          ref.invalidate(unreadNotificationsCountProvider);
        });

        if (!kIsWeb) {
          await PermissionService.requestAllPermissions();
          await _syncGpsWithDutyAndTrips();
        }
      } catch (error, stackTrace) {
        AppLogger.error(
          'Dashboard background initialization warning',
          error,
          stackTrace,
        );
      }
    });

    if (!kIsWeb) {
      try {
        _connectivitySubscription = Connectivity().onConnectivityChanged.listen((
          results,
        ) async {
          final offline =
              results.isEmpty || results.contains(ConnectivityResult.none);
          if (!offline) {
            try {
              final syncService = await SyncService.init();
              await syncService.syncPendingRecords();
              if (mounted) {
                ref.invalidate(driverExpensesProvider);
                ref.invalidate(todayTripsProvider);
              }
            } catch (error, stackTrace) {
              AppLogger.error(
                'Failed to sync pending offline records',
                error,
                stackTrace,
              );
            }
          }
        });
      } catch (error, stackTrace) {
        AppLogger.error('Connectivity listener unavailable', error, stackTrace);
      }
    }
  }

  Future<void> _syncGpsWithDutyAndTrips() async {
    try {
      final profile = await ref.read(driverProfileProvider.future);
      final trips = await ref.read(todayTripsProvider.future);
      final duty = (profile['duty_status'] ?? 'OFF_DUTY')
          .toString()
          .toUpperCase();
      Map<String, dynamic>? activeTrip;
      for (final t in trips) {
        if (t is Map) {
          final st = t['status']?.toString().toUpperCase();
          if (st == 'IN_PROGRESS' ||
              st == 'PAUSED' ||
              st == 'DELAYED' ||
              st == 'ON_HOLD') {
            activeTrip = Map<String, dynamic>.from(t);
            break;
          }
        }
      }
      final hasActiveTrip = activeTrip != null;
      int? activeVehicleId = activeTrip?['vehicle_id'] is int
          ? activeTrip!['vehicle_id'] as int
          : int.tryParse(activeTrip?['vehicle_id']?.toString() ?? '');
      if (activeVehicleId == null) {
        try {
          final assignedVeh = await ref.read(assignedVehicleProvider.future);
          activeVehicleId = assignedVeh['id'] is int
              ? assignedVeh['id'] as int
              : int.tryParse(assignedVeh['id']?.toString() ?? '');
        } catch (_) {}
      }
      await LocationService.setActiveTripContext(
        tripId:
            activeTrip?['trip_id']?.toString() ?? activeTrip?['id']?.toString(),
        vehicleId: activeVehicleId,
      );
      await SecureStorage.setDutyStatus(duty);

      if (duty == 'ON_DUTY' || hasActiveTrip) {
        final started = await LocationService.startTracking();
        if (mounted) {
          setState(() => _gpsTracking = started || LocationService.isTracking);
        }
      } else {
        await LocationService.stopTracking();
        if (mounted) setState(() => _gpsTracking = false);
      }
    } catch (error, stackTrace) {
      AppLogger.error(
        'Failed to synchronize GPS tracking with duty status',
        error,
        stackTrace,
      );
    }
  }

  @override
  void dispose() {
    _connectivitySubscription?.cancel();
    _wsSubscription?.cancel();
    super.dispose();
  }

  void _refreshAll() {
    ref.invalidate(driverProfileProvider);
    ref.invalidate(todayTripsProvider);
    ref.invalidate(assignedVehicleProvider);
    ref.invalidate(walletSummaryProvider);
    ref.invalidate(driverExpensesProvider);
    ref.invalidate(documentsProvider);
    ref.invalidate(unreadNotificationsCountProvider);
    ref.invalidate(notificationsProvider);
  }

  Map<String, dynamic>? _findActiveTrip(List<dynamic> trips) {
    for (final t in trips) {
      if (t is Map) {
        final st = (t['status'] ?? '').toString().toUpperCase();
        if (st == 'IN_PROGRESS' ||
            st == 'PAUSED' ||
            st == 'DELAYED' ||
            st == 'ON_HOLD') {
          return Map<String, dynamic>.from(t);
        }
      }
    }
    return null;
  }

  Map<String, dynamic>? _findNextAssignedTrip(List<dynamic> trips) {
    for (final t in trips) {
      if (t is Map) {
        final st = (t['status'] ?? '').toString().toUpperCase();
        if (st == 'ACCEPTED' ||
            st == 'ASSIGNED' ||
            st == 'DISPATCHED' ||
            st == 'CREATED') {
          return Map<String, dynamic>.from(t);
        }
      }
    }
    return null;
  }

  int? _asInt(dynamic value) {
    if (value is int) return value;
    if (value is num) return value.round();
    if (value is String) return int.tryParse(value.trim());
    return null;
  }

  num? _asNum(dynamic value) {
    if (value is num) return value;
    if (value is String) return num.tryParse(value.trim());
    return null;
  }

  String _resolveOwnerName(
    Map<String, dynamic> profile,
    Map<String, dynamic>? vehicle,
  ) {
    for (final candidate in [
      profile['owner_name'],
      profile['manager_name'],
      profile['company_owner_name'],
      vehicle?['owner_name'],
      profile['company_name'],
    ]) {
      final str = candidate?.toString().trim();
      if (str != null && str.isNotEmpty) {
        return extractFirstName(str, fallback: str);
      }
    }
    return 'Owner';
  }

  String _resolveOwnerPhone(
    Map<String, dynamic> profile,
    Map<String, dynamic>? vehicle,
  ) {
    for (final candidate in [
      profile['owner_phone'],
      profile['manager_phone'],
      profile['company_phone'],
      profile['support_phone'],
      profile['dispatch_phone'],
      vehicle?['owner_phone'],
    ]) {
      final str = candidate?.toString().trim();
      if (str != null && str.isNotEmpty) return str;
    }
    return '';
  }

  String? _resolveOwnerMessage(
    List<dynamic> notifications,
    DriverStrings strings,
    bool hasGpsIssue,
  ) {
    for (final n in notifications) {
      if (n is Map && n['is_read'] != true) {
        final type = (n['type'] ?? n['category'] ?? '')
            .toString()
            .toLowerCase();
        if (type.contains('owner') ||
            type.contains('message') ||
            type.contains('dispatch') ||
            type.contains('alert') ||
            type.contains('gps')) {
          final text = (n['message'] ?? n['body'] ?? n['title'] ?? '')
              .toString()
              .trim();
          if (text.isNotEmpty) return text;
        }
      }
    }
    if (hasGpsIssue) {
      return strings.gpsWarning;
    }
    return null;
  }

  Future<void> _launchTel(String phone) async {
    final cleaned = phone.replaceAll(RegExp(r'[^0-9+]'), '');
    if (cleaned.isEmpty) return;
    final uri = Uri(scheme: 'tel', path: cleaned);
    try {
      await launchUrl(uri);
    } catch (_) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Could not open dialer for $phone')),
        );
      }
    }
  }

  Future<void> _handleCallOwner(String ownerPhone, DriverStrings strings) async {
    if (widget.onCallOwner != null) {
      await widget.onCallOwner!(ownerPhone);
      return;
    }
    if (ownerPhone.isEmpty) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(strings.ownerPhoneUnavailable),
            backgroundColor: SC1Colors.graphite,
          ),
        );
      }
      return;
    }
    await _launchTel(ownerPhone);
  }

  void _handleHelpSupport() {
    if (widget.onHelpSupport != null) {
      widget.onHelpSupport!();
      return;
    }
    context.go('/support');
  }

  void _handleUploadOdometer() {
    if (widget.onUploadOdometer != null) {
      widget.onUploadOdometer!();
      return;
    }
    context.push('/expense/create?category=FUEL&capture=odometer');
  }

  void _handleLogDieselBill() {
    if (widget.onLogDieselBill != null) {
      widget.onLogDieselBill!();
      return;
    }
    context.push('/expense/create?category=FUEL&capture=receipt');
  }

  void _handleLogCashExpense() {
    if (widget.onLogCashExpense != null) {
      widget.onLogCashExpense!();
      return;
    }
    context.push('/expense/create?category=TOLL');
  }

  Future<void> _handlePauseResume(Map<String, dynamic> trip) async {
    final tripId = _asInt(trip['id']);
    if (tripId == null || _tripActionBusy) return;
    final st = (trip['status'] ?? '').toString().toUpperCase();
    final isPaused = st == 'PAUSED' || st == 'ON_HOLD';

    setState(() => _tripActionBusy = true);
    try {
      if (widget.onPauseResumeTrip != null) {
        await widget.onPauseResumeTrip!(tripId, isPaused);
      } else {
        final repo = ref.read(tripRepositoryProvider);
        if (isPaused) {
          await repo.resumeTrip(tripId);
        } else {
          await repo.pauseTrip(tripId);
        }
        ref.invalidate(todayTripsProvider);
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(extractErrorMessage(e)),
            backgroundColor: SC1Colors.sosBorder,
          ),
        );
      }
    } finally {
      if (mounted) setState(() => _tripActionBusy = false);
    }
  }

  Future<void> _handleCompleteTrip(
    Map<String, dynamic> trip,
    DriverStrings strings,
  ) async {
    final tripId = _asInt(trip['id']);
    if (tripId == null || _completingBusy) return;

    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        backgroundColor: SC1Colors.cardSurface,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
        title: Text(
          strings.completeTripConfirmTitle,
          style: SC1Typography.ui(fontSize: 17, fontWeight: FontWeight.w700),
        ),
        content: Text(
          strings.completeTripConfirmBody,
          style: SC1Typography.ui(fontSize: 14, color: SC1Colors.textBody),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx, false),
            child: Text(
              strings.cancel,
              style: SC1Typography.ui(
                fontSize: 14,
                fontWeight: FontWeight.w600,
                color: SC1Colors.textMuted,
              ),
            ),
          ),
          ElevatedButton(
            style: ElevatedButton.styleFrom(
              backgroundColor: SC1Colors.graphite,
              foregroundColor: Colors.white,
              minimumSize: const Size(0, 44),
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(10),
              ),
            ),
            onPressed: () => Navigator.pop(ctx, true),
            child: Text(
              strings.confirm,
              style: SC1Typography.ui(
                fontSize: 14,
                fontWeight: FontWeight.w600,
                color: Colors.white,
              ),
            ),
          ),
        ],
      ),
    );

    if (confirmed != true || !mounted) return;

    setState(() => _completingBusy = true);
    try {
      if (widget.onCompleteTrip != null) {
        await widget.onCompleteTrip!(tripId);
      } else {
        final repo = ref.read(tripRepositoryProvider);
        await repo.completeTrip(tripId);
        ref.invalidate(todayTripsProvider);
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(extractErrorMessage(e)),
            backgroundColor: SC1Colors.sosBorder,
          ),
        );
      }
    } finally {
      if (mounted) setState(() => _completingBusy = false);
    }
  }

  Future<void> _handleStartTrip(Map<String, dynamic>? nextTrip) async {
    final tripId = _asInt(nextTrip?['id']);
    setState(() => _tripActionBusy = true);
    try {
      if (widget.onStartTrip != null) {
        await widget.onStartTrip!(tripId);
      } else if (tripId != null) {
        final repo = ref.read(tripRepositoryProvider);
        await repo.startTrip(tripId);
        ref.invalidate(todayTripsProvider);
      } else {
        context.go('/trips');
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(extractErrorMessage(e)),
            backgroundColor: SC1Colors.sosBorder,
          ),
        );
      }
    } finally {
      if (mounted) setState(() => _tripActionBusy = false);
    }
  }

  void _showEmergencySheet(String ownerPhone, DriverStrings strings) {
    if (widget.onSos != null) {
      widget.onSos!();
      return;
    }

    showModalBottomSheet<void>(
      context: context,
      backgroundColor: SC1Colors.cardSurface,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(20)),
      ),
      builder: (ctx) => SafeArea(
        child: Padding(
          padding: const EdgeInsets.fromLTRB(16, 16, 16, 20),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(
                strings.emergencySheetTitle,
                style: SC1Typography.ui(
                  fontSize: 17,
                  fontWeight: FontWeight.w700,
                ),
              ),
              const SizedBox(height: 14),
              _SC1Button(
                height: 48,
                backgroundColor: SC1Colors.graphite,
                foregroundColor: Colors.white,
                icon: Icons.phone_outlined,
                label: strings.callOwner,
                onTap: () {
                  Navigator.pop(ctx);
                  _handleCallOwner(ownerPhone, strings);
                },
              ),
              const SizedBox(height: 10),
              _SC1Button(
                height: 48,
                backgroundColor: SC1Colors.sosFill,
                borderColor: SC1Colors.sosBorder,
                foregroundColor: Colors.white,
                icon: Icons.emergency_outlined,
                label: strings.emergencyHelpline,
                onTap: () {
                  Navigator.pop(ctx);
                  _launchTel('112');
                },
              ),
              const SizedBox(height: 10),
              _SC1Button(
                height: 48,
                backgroundColor: SC1Colors.warmStone,
                borderColor: SC1Colors.warmStoneBorder,
                foregroundColor: SC1Colors.textPrimary,
                icon: Icons.warning_amber_rounded,
                label: strings.openFullSos,
                onTap: () {
                  Navigator.pop(ctx);
                  context.push('/emergency');
                },
              ),
            ],
          ),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final locale = ref.watch(driverLocaleProvider);
    final strings = ref.watch(driverStringsProvider);
    final profileAsync = ref.watch(driverProfileProvider);
    final tripsAsync = ref.watch(todayTripsProvider);
    final vehicleAsync = ref.watch(assignedVehicleProvider);
    final notificationsAsync = ref.watch(notificationsProvider);

    final profile = profileAsync.valueOrNull ?? <String, dynamic>{};
    final vehicle = vehicleAsync.valueOrNull;
    final trips = tripsAsync.valueOrNull ?? const [];
    final notifications = notificationsAsync.valueOrNull ?? const [];

    final fullName = profile['name']?.toString() ?? 'Driver';
    final firstName = extractFirstName(fullName);
    final phone = profile['phone_number']?.toString() ?? '';
    final fleet = profile['company_name']?.toString() ?? 'SC1 Fleet';
    final dutyStr = (profile['duty_status'] ?? 'OFF_DUTY')
        .toString()
        .toUpperCase();
    final vStatus = (profile['verification_status'] ?? 'APPROVED')
        .toString()
        .toUpperCase();
    final ownerName = _resolveOwnerName(profile, vehicle);
    final ownerPhone = _resolveOwnerPhone(profile, vehicle);

    final activeTrip = _findActiveTrip(trips);
    final nextAssignedTrip = activeTrip == null
        ? _findNextAssignedTrip(trips)
        : null;

    final rawPlate = (activeTrip?['vehicle_registration'] ??
            activeTrip?['registration_number'] ??
            vehicle?['registration_number'] ??
            '')
        .toString();
    final plateDisplay = rawPlate.trim().isNotEmpty
        ? formatIndianPlate(rawPlate)
        : strings.noVehicleAssigned;

    final vehicleModel = [
      (vehicle?['make'] ?? vehicle?['brand'] ?? activeTrip?['vehicle_make'] ?? '')
          .toString()
          .trim(),
      (vehicle?['model'] ?? activeTrip?['vehicle_model'] ?? '')
          .toString()
          .trim(),
    ].where((s) => s.isNotEmpty).join(' ');

    final odometerRaw = _asNum(
      vehicle?['current_odometer'] ??
          vehicle?['odometer'] ??
          activeTrip?['current_odometer'] ??
          activeTrip?['start_odometer'],
    );
    final odometerDisplay = odometerRaw != null
        ? '${formatIndianNumber(odometerRaw)} km'
        : '-- km';

    final hasGpsIssue = activeTrip != null && !_gpsTracking;
    final bannerMessage = _resolveOwnerMessage(
      notifications,
      strings,
      hasGpsIssue,
    );

    final topInset = MediaQuery.paddingOf(context).top;
    const double headerContentHeight = 96;
    const double overlapAmount = 24;
    final double headerTotalHeight = topInset + headerContentHeight;

    return AnnotatedRegion<SystemUiOverlayStyle>(
      value: SC1Theme.darkHeaderOverlay,
      child: Scaffold(
        key: _scaffoldKey,
        backgroundColor: SC1Colors.warmPaper,
        drawer: VahanNavigationDrawer(
          driverName: fullName,
          companyName: fleet,
          phoneNumber: phone,
          verificationStatus: vStatus,
          dutyStatus: dutyStr,
          onLogout: () => ref.read(authServiceProvider).logout(),
        ),
        body: profileAsync.isLoading && profile.isEmpty
            ? Column(
                children: [
                  _buildHeader(
                    context: context,
                    topInset: topInset,
                    totalHeight: headerTotalHeight,
                    firstName: firstName,
                    locale: locale,
                    strings: strings,
                    ownerPhone: ownerPhone,
                  ),
                  Expanded(
                    child: Center(
                      child: Column(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          const SizedBox(
                            width: 24,
                            height: 24,
                            child: CircularProgressIndicator(
                              strokeWidth: 2.2,
                              color: SC1Colors.graphite,
                            ),
                          ),
                          const SizedBox(height: 12),
                          Text(
                            strings.loading,
                            style: SC1Typography.ui(
                              fontSize: 13,
                              color: SC1Colors.textMuted,
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),
                ],
              )
            : RefreshIndicator(
                color: SC1Colors.graphite,
                onRefresh: () async => _refreshAll(),
                child: SingleChildScrollView(
                  physics: const AlwaysScrollableScrollPhysics(),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      // A + B: Dark Matte Graphite Header overlapped by Card 1
                      Stack(
                        clipBehavior: Clip.none,
                        children: [
                          _buildHeader(
                            context: context,
                            topInset: topInset,
                            totalHeight: headerTotalHeight,
                            firstName: firstName,
                            locale: locale,
                            strings: strings,
                            ownerPhone: ownerPhone,
                          ),
                          Padding(
                            padding: EdgeInsets.only(
                              top: headerTotalHeight - overlapAmount,
                              left: 16,
                              right: 16,
                            ),
                            child: _buildTruckAndTripCard(
                              strings: strings,
                              plateDisplay: plateDisplay,
                              hasPlate: rawPlate.trim().isNotEmpty,
                              vehicleModel: vehicleModel,
                              activeTrip: activeTrip,
                              nextAssignedTrip: nextAssignedTrip,
                            ),
                          ),
                        ],
                      ),

                      if (profileAsync.hasError && profile.isEmpty) ...[
                        const SizedBox(height: 12),
                        Padding(
                          padding: const EdgeInsets.symmetric(horizontal: 16),
                          child: Container(
                            padding: const EdgeInsets.all(12),
                            decoration: BoxDecoration(
                              color: SC1Colors.ownerBannerBg,
                              borderRadius: BorderRadius.circular(12),
                              border: Border.all(
                                color: SC1Colors.ownerBannerBorder,
                              ),
                            ),
                            child: Row(
                              children: [
                                Expanded(
                                  child: Text(
                                    profileAsync.error
                                        .toString()
                                        .replaceFirst('Exception: ', ''),
                                    style: SC1Typography.ui(
                                      fontSize: 12.5,
                                      color: SC1Colors.textBody,
                                    ),
                                  ),
                                ),
                                TextButton(
                                  onPressed: _refreshAll,
                                  child: Text(
                                    strings.retry,
                                    style: SC1Typography.ui(
                                      fontSize: 12.5,
                                      fontWeight: FontWeight.w700,
                                      color: SC1Colors.graphite,
                                    ),
                                  ),
                                ),
                              ],
                            ),
                          ),
                        ),
                      ],

                      // C. Card 2: Odometer & Diesel
                      const SizedBox(height: 14),
                      Padding(
                        padding: const EdgeInsets.symmetric(horizontal: 16),
                        child: _buildOdometerAndDieselCard(
                          strings: strings,
                          odometerDisplay: odometerDisplay,
                        ),
                      ),

                      // D. Owner Message Callout Banner
                      if (bannerMessage != null &&
                          bannerMessage.isNotEmpty) ...[
                        const SizedBox(height: 14),
                        Padding(
                          padding: const EdgeInsets.symmetric(horizontal: 16),
                          child: _buildOwnerMessageBanner(
                            strings: strings,
                            ownerName: ownerName,
                            message: bannerMessage,
                          ),
                        ),
                      ],

                      // E. Quick Contact Action Row
                      const SizedBox(height: 14),
                      Padding(
                        padding: const EdgeInsets.fromLTRB(16, 0, 16, 20),
                        child: Row(
                          children: [
                            Expanded(
                              child: _SC1Button(
                                key: const ValueKey('btn_call_owner'),
                                height: 48,
                                backgroundColor: SC1Colors.graphite,
                                foregroundColor: Colors.white,
                                icon: Icons.phone_outlined,
                                iconSize: 18,
                                label: strings.callOwner,
                                fontSize: 13.5,
                                fontWeight: FontWeight.w600,
                                onTap: () =>
                                    _handleCallOwner(ownerPhone, strings),
                              ),
                            ),
                            const SizedBox(width: 10),
                            Expanded(
                              child: _SC1Button(
                                key: const ValueKey('btn_help_support'),
                                height: 48,
                                backgroundColor: SC1Colors.cardSurface,
                                borderColor: SC1Colors.warmStoneBorder,
                                foregroundColor: SC1Colors.textPrimary,
                                icon: Icons.phone_in_talk_outlined,
                                iconColor: SC1Colors.helpPhoneRed,
                                iconSize: 18,
                                label: strings.helpSupport,
                                fontSize: 13.5,
                                fontWeight: FontWeight.w600,
                                onTap: _handleHelpSupport,
                              ),
                            ),
                          ],
                        ),
                      ),
                    ],
                  ),
                ),
              ),
      ),
    );
  }

  Widget _buildHeader({
    required BuildContext context,
    required double topInset,
    required double totalHeight,
    required String firstName,
    required DriverLocale locale,
    required DriverStrings strings,
    required String ownerPhone,
  }) {
    return Container(
      height: totalHeight,
      width: double.infinity,
      color: SC1Colors.graphite,
      padding: EdgeInsets.fromLTRB(16, topInset + 10, 16, 24),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.center,
        children: [
          // Left Column: Title + Greeting (tappable to open drawer)
          Expanded(
            child: GestureDetector(
              behavior: HitTestBehavior.opaque,
              onTap: () => _scaffoldKey.currentState?.openDrawer(),
              child: Column(
                mainAxisAlignment: MainAxisAlignment.center,
                crossAxisAlignment: CrossAxisAlignment.start,
                mainAxisSize: MainAxisSize.min,
                children: [
                  Text(
                    strings.appTitle,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: SC1Typography.ui(
                      fontSize: 20,
                      fontWeight: FontWeight.w700,
                      color: Colors.white,
                      height: 1.15,
                    ),
                  ),
                  const SizedBox(height: 3),
                  Text(
                    strings.greeting(firstName),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: SC1Typography.ui(
                      fontSize: 13,
                      fontWeight: FontWeight.w400,
                      color: SC1Colors.textMutedOnDark,
                      height: 1.2,
                    ),
                  ),
                ],
              ),
            ),
          ),
          const SizedBox(width: 8),

          // Right Row: Language toggle + SOS
          Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              _LanguageToggle(
                locale: locale,
                englishLabel: strings.englishLabel,
                hindiLabel: strings.hindiLabel,
                onChanged: (next) {
                  ref.read(driverLocaleProvider.notifier).setLocale(next);
                },
              ),
              const SizedBox(width: 8),
              Material(
                color: Colors.transparent,
                child: InkWell(
                  key: const ValueKey('btn_sos'),
                  onTap: () => _showEmergencySheet(ownerPhone, strings),
                  borderRadius: BorderRadius.circular(8),
                  child: Container(
                    height: 34,
                    padding: const EdgeInsets.symmetric(horizontal: 12),
                    decoration: BoxDecoration(
                      color: SC1Colors.sosFill,
                      borderRadius: BorderRadius.circular(8),
                      border: Border.all(
                        color: SC1Colors.sosBorder,
                        width: 1,
                      ),
                    ),
                    alignment: Alignment.center,
                    child: Text(
                      strings.sos,
                      style: SC1Typography.ui(
                        fontSize: 12,
                        fontWeight: FontWeight.w700,
                        color: Colors.white,
                        letterSpacing: 0.3,
                      ),
                    ),
                  ),
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }

  Widget _buildTruckAndTripCard({
    required DriverStrings strings,
    required String plateDisplay,
    required bool hasPlate,
    required String vehicleModel,
    required Map<String, dynamic>? activeTrip,
    required Map<String, dynamic>? nextAssignedTrip,
  }) {
    final tripStatus = (activeTrip?['status'] ?? '').toString().toUpperCase();
    final isPaused = tripStatus == 'PAUSED' || tripStatus == 'ON_HOLD';

    final originRaw = (activeTrip?['origin_location'] ??
            activeTrip?['origin_city'] ??
            activeTrip?['origin'])
        ?.toString();
    final destRaw = (activeTrip?['destination_location'] ??
            activeTrip?['destination_city'] ??
            activeTrip?['destination'])
        ?.toString();
    final origin = shortenPlaceName(originRaw, 'Origin');
    final dest = shortenPlaceName(destRaw, 'Destination');

    final distanceNum = _asNum(
      activeTrip?['planned_distance'] ??
          activeTrip?['distance_km'] ??
          activeTrip?['total_distance_km'],
    );
    final highway = (activeTrip?['highway'] ??
            activeTrip?['corridor'] ??
            activeTrip?['route_name'])
        ?.toString()
        .trim();
    final speedNum = _asNum(
      activeTrip?['current_speed_kmh'] ?? activeTrip?['speed_kmh'],
    );

    final metaParts = <String>[
      if (distanceNum != null && distanceNum > 0)
        '${formatIndianNumber(distanceNum)} km',
      if (highway != null && highway.isNotEmpty) highway,
      isPaused ? strings.tripPaused : strings.tripActive,
    ];

    final statusDotColor =
        isPaused ? SC1Colors.pausedAmber : SC1Colors.liveGreen;
    final statusText = isPaused
        ? strings.tripPaused
        : (speedNum != null && speedNum > 0
            ? '${strings.inTransit} • ${formatIndianNumber(speedNum)} km/h'
            : strings.inTransit);

    return Container(
      decoration: SC1Theme.cardDecoration,
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            strings.truckAndTrip,
            style: SC1Typography.ui(
              fontSize: 12,
              fontWeight: FontWeight.w600,
              color: SC1Colors.textMuted,
            ),
          ),
          const SizedBox(height: 10),

          // Commercial yellow-strip plate badge
          Container(
            height: 38,
            decoration: BoxDecoration(
              color: Colors.white,
              borderRadius: BorderRadius.circular(8),
              border: Border.all(color: SC1Colors.plateBorder, width: 1),
            ),
            child: ClipRRect(
              borderRadius: BorderRadius.circular(7),
              child: Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  if (hasPlate)
                    Container(
                      width: 6,
                      height: double.infinity,
                      color: SC1Colors.amberPlate,
                    ),
                  Padding(
                    padding: const EdgeInsets.symmetric(horizontal: 12),
                    child: Text(
                      plateDisplay,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: SC1Typography.mono(
                        fontSize: 16,
                        fontWeight: FontWeight.w700,
                        letterSpacing: 1.0,
                        color: SC1Colors.textPrimary,
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ),

          if (vehicleModel.isNotEmpty) ...[
            const SizedBox(height: 6),
            Text(
              vehicleModel,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: SC1Typography.ui(
                fontSize: 13,
                fontWeight: FontWeight.w400,
                color: SC1Colors.textMuted,
              ),
            ),
          ],

          const Padding(
            padding: EdgeInsets.symmetric(vertical: 12),
            child: Divider(height: 1, thickness: 1, color: SC1Colors.divider),
          ),

          if (activeTrip != null) ...[
            InkWell(
              onTap: () {
                final id = _asInt(activeTrip['id']);
                if (id != null) {
                  context.push('/trip/$id/active');
                }
              },
              borderRadius: BorderRadius.circular(8),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    '$origin → $dest',
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: SC1Typography.ui(
                      fontSize: 18,
                      fontWeight: FontWeight.w700,
                      color: SC1Colors.textPrimary,
                      height: 1.25,
                    ),
                  ),
                  const SizedBox(height: 4),
                  Text(
                    metaParts.join(' • '),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: SC1Typography.ui(
                      fontSize: 13,
                      color: SC1Colors.textMuted,
                    ),
                  ),
                  const SizedBox(height: 8),
                  Row(
                    children: [
                      Container(
                        width: 8,
                        height: 8,
                        decoration: BoxDecoration(
                          color: statusDotColor,
                          shape: BoxShape.circle,
                        ),
                      ),
                      const SizedBox(width: 7),
                      Flexible(
                        child: Text(
                          statusText,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: SC1Typography.mono(
                            fontSize: 12.5,
                            fontWeight: FontWeight.w600,
                            color: SC1Colors.textPrimary,
                          ),
                        ),
                      ),
                    ],
                  ),
                ],
              ),
            ),
            const Padding(
              padding: EdgeInsets.symmetric(vertical: 14),
              child: Divider(height: 1, thickness: 1, color: SC1Colors.divider),
            ),
            Row(
              children: [
                Expanded(
                  child: _SC1Button(
                    key: const ValueKey('btn_pause_resume_trip'),
                    height: 46,
                    backgroundColor: SC1Colors.warmStone,
                    borderColor: SC1Colors.warmStoneBorder,
                    foregroundColor: SC1Colors.textPrimary,
                    icon: isPaused
                        ? Icons.play_arrow_rounded
                        : Icons.pause_rounded,
                    iconSize: 18,
                    label: isPaused ? strings.resumeTrip : strings.pauseTrip,
                    fontSize: 13.5,
                    fontWeight: FontWeight.w600,
                    isLoading: _tripActionBusy,
                    onTap: () => _handlePauseResume(activeTrip),
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: _SC1Button(
                    key: const ValueKey('btn_complete_trip'),
                    height: 46,
                    backgroundColor: SC1Colors.graphite,
                    foregroundColor: Colors.white,
                    icon: Icons.check_rounded,
                    iconSize: 18,
                    label: strings.completeTrip,
                    fontSize: 13.5,
                    fontWeight: FontWeight.w600,
                    isLoading: _completingBusy,
                    onTap: () => _handleCompleteTrip(activeTrip, strings),
                  ),
                ),
              ],
            ),
          ] else ...[
            Text(
              strings.noActiveTrip,
              style: SC1Typography.ui(
                fontSize: 16,
                fontWeight: FontWeight.w700,
                color: SC1Colors.textPrimary,
              ),
            ),
            const SizedBox(height: 4),
            Text(
              strings.noActiveTripSub,
              style: SC1Typography.ui(
                fontSize: 13,
                color: SC1Colors.textMuted,
              ),
            ),
            const SizedBox(height: 14),
            _SC1Button(
              key: const ValueKey('btn_start_trip'),
              height: 48,
              backgroundColor: SC1Colors.graphite,
              foregroundColor: Colors.white,
              icon: Icons.play_arrow_rounded,
              iconSize: 20,
              label: strings.startTrip,
              fontSize: 14,
              fontWeight: FontWeight.w600,
              isLoading: _tripActionBusy,
              onTap: () => _handleStartTrip(nextAssignedTrip),
            ),
          ],
        ],
      ),
    );
  }

  Widget _buildOdometerAndDieselCard({
    required DriverStrings strings,
    required String odometerDisplay,
  }) {
    return Container(
      decoration: SC1Theme.cardDecoration,
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(
            strings.odometerAndDiesel,
            style: SC1Typography.ui(
              fontSize: 12,
              fontWeight: FontWeight.w600,
              color: SC1Colors.textMuted,
            ),
          ),
          const SizedBox(height: 12),

          // Odometer Row
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            crossAxisAlignment: CrossAxisAlignment.center,
            children: [
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      strings.odometer,
                      style: SC1Typography.ui(
                        fontSize: 12,
                        fontWeight: FontWeight.w500,
                        color: SC1Colors.textMuted,
                      ),
                    ),
                    const SizedBox(height: 2),
                    Text(
                      odometerDisplay,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: SC1Typography.mono(
                        fontSize: 22,
                        fontWeight: FontWeight.w700,
                        color: SC1Colors.textPrimary,
                      ),
                    ),
                  ],
                ),
              ),
              const SizedBox(width: 10),
              Material(
                color: Colors.transparent,
                child: InkWell(
                  key: const ValueKey('btn_upload_photo'),
                  onTap: _handleUploadOdometer,
                  borderRadius: BorderRadius.circular(10),
                  child: Container(
                    height: 40,
                    padding: const EdgeInsets.symmetric(horizontal: 14),
                    decoration: SC1Theme.secondaryButtonDecoration,
                    alignment: Alignment.center,
                    child: Text(
                      strings.uploadPhoto,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: SC1Typography.ui(
                        fontSize: 13,
                        fontWeight: FontWeight.w600,
                        color: SC1Colors.textPrimary,
                      ),
                    ),
                  ),
                ),
              ),
            ],
          ),

          const SizedBox(height: 14),

          // Primary Full-Width CTA: Log Diesel Bill
          _SC1Button(
            key: const ValueKey('btn_log_diesel_bill'),
            height: 48,
            backgroundColor: SC1Colors.graphite,
            foregroundColor: Colors.white,
            icon: Icons.camera_alt_outlined,
            iconSize: 19,
            label: strings.logDieselBill,
            fontSize: 14,
            fontWeight: FontWeight.w600,
            onTap: _handleLogDieselBill,
          ),

          const SizedBox(height: 10),

          // Secondary Full-Width CTA: ₹ Log Cash Expense (2-line centered)
          Material(
            color: Colors.transparent,
            child: InkWell(
              key: const ValueKey('btn_log_cash_expense'),
              onTap: _handleLogCashExpense,
              borderRadius: BorderRadius.circular(10),
              child: Container(
                height: 56,
                width: double.infinity,
                padding: const EdgeInsets.symmetric(horizontal: 12),
                decoration: SC1Theme.secondaryButtonDecoration,
                child: Column(
                  mainAxisAlignment: MainAxisAlignment.center,
                  children: [
                    Text(
                      '₹ ${strings.logCashExpense}',
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      textAlign: TextAlign.center,
                      style: SC1Typography.ui(
                        fontSize: 14,
                        fontWeight: FontWeight.w600,
                        color: SC1Colors.textPrimary,
                        height: 1.2,
                      ),
                    ),
                    const SizedBox(height: 1),
                    Text(
                      strings.cashExpenseSub,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      textAlign: TextAlign.center,
                      style: SC1Typography.ui(
                        fontSize: 12,
                        fontWeight: FontWeight.w400,
                        color: SC1Colors.textMuted,
                        height: 1.2,
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildOwnerMessageBanner({
    required DriverStrings strings,
    required String ownerName,
    required String message,
  }) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
      decoration: BoxDecoration(
        color: SC1Colors.ownerBannerBg,
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: SC1Colors.ownerBannerBorder, width: 1),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Padding(
            padding: EdgeInsets.only(top: 1),
            child: Icon(
              Icons.sticky_note_2_outlined,
              size: 18,
              color: SC1Colors.ownerBannerIcon,
            ),
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  strings.ownerMessage(ownerName),
                  style: SC1Typography.ui(
                    fontSize: 13,
                    fontWeight: FontWeight.w700,
                    color: SC1Colors.textPrimary,
                    height: 1.25,
                  ),
                ),
                const SizedBox(height: 2),
                Text(
                  message,
                  style: SC1Typography.ui(
                    fontSize: 13,
                    fontWeight: FontWeight.w400,
                    color: SC1Colors.textBody,
                    height: 1.3,
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _LanguageToggle extends StatelessWidget {
  const _LanguageToggle({
    required this.locale,
    required this.englishLabel,
    required this.hindiLabel,
    required this.onChanged,
  });

  final DriverLocale locale;
  final String englishLabel;
  final String hindiLabel;
  final ValueChanged<DriverLocale> onChanged;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.all(3),
      decoration: BoxDecoration(
        color: SC1Colors.graphiteSurface,
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: SC1Colors.graphiteBorder, width: 1),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          _segment(
            key: const ValueKey('lang_en'),
            label: englishLabel,
            active: locale == DriverLocale.en,
            onTap: () => onChanged(DriverLocale.en),
          ),
          _segment(
            key: const ValueKey('lang_hi'),
            label: hindiLabel,
            active: locale == DriverLocale.hi,
            onTap: () => onChanged(DriverLocale.hi),
          ),
        ],
      ),
    );
  }

  Widget _segment({
    required Key key,
    required String label,
    required bool active,
    required VoidCallback onTap,
  }) {
    return Material(
      color: Colors.transparent,
      child: InkWell(
        key: key,
        onTap: onTap,
        borderRadius: BorderRadius.circular(6),
        child: Container(
          padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 5),
          decoration: BoxDecoration(
            color: active ? Colors.white : Colors.transparent,
            borderRadius: BorderRadius.circular(6),
          ),
          child: Text(
            label,
            style: SC1Typography.ui(
              fontSize: 11.5,
              fontWeight: active ? FontWeight.w700 : FontWeight.w500,
              color: active ? SC1Colors.textPrimary : SC1Colors.textMutedOnDark,
              height: 1.1,
            ),
          ),
        ),
      ),
    );
  }
}

class _SC1Button extends StatelessWidget {
  const _SC1Button({
    super.key,
    required this.height,
    required this.backgroundColor,
    required this.foregroundColor,
    required this.label,
    required this.onTap,
    this.borderColor,
    this.icon,
    this.iconColor,
    this.iconSize = 18,
    this.fontSize = 14,
    this.fontWeight = FontWeight.w600,
    this.isLoading = false,
  });

  final double height;
  final Color backgroundColor;
  final Color foregroundColor;
  final Color? borderColor;
  final IconData? icon;
  final Color? iconColor;
  final double iconSize;
  final String label;
  final double fontSize;
  final FontWeight fontWeight;
  final bool isLoading;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return Material(
      color: Colors.transparent,
      child: InkWell(
        onTap: isLoading ? null : onTap,
        borderRadius: BorderRadius.circular(10),
        child: Container(
          height: height,
          padding: const EdgeInsets.symmetric(horizontal: 10),
          decoration: BoxDecoration(
            color: backgroundColor,
            borderRadius: BorderRadius.circular(10),
            border: borderColor != null
                ? Border.all(color: borderColor!, width: 1)
                : null,
          ),
          child: Center(
            child: isLoading
                ? SizedBox(
                    width: 18,
                    height: 18,
                    child: CircularProgressIndicator(
                      strokeWidth: 2,
                      color: foregroundColor,
                    ),
                  )
                : Row(
                    mainAxisAlignment: MainAxisAlignment.center,
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      if (icon != null) ...[
                        Icon(
                          icon,
                          size: iconSize,
                          color: iconColor ?? foregroundColor,
                        ),
                        const SizedBox(width: 6),
                      ],
                      Flexible(
                        child: Text(
                          label,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: SC1Typography.ui(
                            fontSize: fontSize,
                            fontWeight: fontWeight,
                            color: foregroundColor,
                            height: 1.15,
                          ),
                        ),
                      ),
                    ],
                  ),
          ),
        ),
      ),
    );
  }
}
