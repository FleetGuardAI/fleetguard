import 'dart:async';
import 'package:connectivity_plus/connectivity_plus.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../../core/config/theme/app_colors.dart';
import '../../../../core/network/api_client.dart';
import '../../../../core/network/api_endpoints.dart';
import '../../../../core/services/auth_service.dart';
import '../../../../core/services/location_service.dart';
import '../../../../core/services/notification_service.dart';
import '../../../../core/services/permission_service.dart';
import '../../../../core/services/websocket_service.dart';
import '../../../../core/storage/secure_storage.dart';
import '../../../../core/utils/logger.dart';
import '../../../../core/widgets/vahan_widgets.dart';
import '../../../../services/sync_service.dart';
import '../../../documents/presentation/providers/documents_provider.dart';
import '../../../expense/presentation/providers/expense_provider.dart';
import '../../../notifications/data/notification_repository.dart';
import '../../../wallet/presentation/providers/wallet_provider.dart';
import '../providers/dashboard_providers.dart';

class DashboardScreen extends ConsumerStatefulWidget {
  const DashboardScreen({super.key});

  @override
  ConsumerState<DashboardScreen> createState() => _DashboardScreenState();
}

class _DashboardScreenState extends ConsumerState<DashboardScreen> {
  bool _isOffline = false;
  bool _gpsTracking = false;
  String _lastDutyStatus = 'OFF_DUTY';
  late StreamSubscription<List<ConnectivityResult>> _connectivitySubscription;
  late final WebSocketService _wsService;
  StreamSubscription<Map<String, dynamic>>? _wsSubscription;

  @override
  void initState() {
    super.initState();
    _wsService = ref.read(webSocketServiceProvider);
    _gpsTracking = LocationService.isTracking;

    WidgetsBinding.instance.addPostFrameCallback((_) async {
      final dio = ref.read(apiClientProvider).dio;
      NotificationService.registerFcmToken(dio);
      await _wsService.connect();
      _wsSubscription = _wsService.messages.listen((msg) {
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
            channelId: eventType.contains('expense') ? 'expenses' : 'general',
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

      await PermissionService.requestAllPermissions();
      await _syncGpsWithDutyAndTrips();
    });

    _connectivitySubscription = Connectivity().onConnectivityChanged.listen((
      results,
    ) async {
      final offline =
          results.isEmpty || results.contains(ConnectivityResult.none);
      if (mounted) {
        setState(() => _isOffline = offline);
      }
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
          if (st == 'IN_PROGRESS' || st == 'PAUSED' || st == 'DELAYED' || st == 'ON_HOLD') {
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
        tripId: activeTrip?['trip_id']?.toString() ?? activeTrip?['id']?.toString(),
        vehicleId: activeVehicleId,
      );
      _lastDutyStatus = duty;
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
    _connectivitySubscription.cancel();
    _wsSubscription?.cancel();
    super.dispose();
  }

  Future<void> _changeDutyStatus(String nextStatus) async {
    try {
      final dio = ref.read(apiClientProvider).dio;
      String endpoint;
      if (nextStatus == 'ON_DUTY') {
        endpoint = _lastDutyStatus == 'ON_BREAK'
            ? ApiEndpoints.dutyResume
            : ApiEndpoints.dutyStart;
      } else if (nextStatus == 'ON_BREAK') {
        endpoint = ApiEndpoints.dutyBreak;
      } else if (nextStatus == 'OFF_DUTY') {
        endpoint = ApiEndpoints.dutyEnd;
      } else {
        return;
      }

      await dio.post(endpoint);
      _lastDutyStatus = nextStatus;
      await SecureStorage.setDutyStatus(nextStatus);
      if (nextStatus == 'ON_DUTY') {
        await LocationService.startTracking();
      } else {
        await LocationService.stopTracking();
      }
      if (mounted) {
        setState(() => _gpsTracking = LocationService.isTracking);
        ref.invalidate(driverProfileProvider);
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text('Duty updated: ${nextStatus.replaceAll('_', ' ')}'),
            backgroundColor: AppColors.primaryDark,
          ),
        );
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(extractErrorMessage(e)),
            backgroundColor: AppColors.error,
          ),
        );
      }
    }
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

  @override
  Widget build(BuildContext context) {
    final profileAsync = ref.watch(driverProfileProvider);
    final tripsAsync = ref.watch(todayTripsProvider);
    final vehicleAsync = ref.watch(assignedVehicleProvider);
    final walletAsync = ref.watch(walletSummaryProvider);
    final expensesAsync = ref.watch(driverExpensesProvider);
    final docsAsync = ref.watch(documentsProvider);
    final unreadCount =
        ref.watch(unreadNotificationsCountProvider).valueOrNull ?? 0;

    return profileAsync.when(
      loading: () => const Scaffold(
        appBar: VahanAppHeader(title: 'THE VAHAN Driver'),
        body: LoadingState(message: 'Loading driver workspace...'),
      ),
      error: (err, _) => Scaffold(
        appBar: const VahanAppHeader(title: 'THE VAHAN Driver'),
        body: ErrorState(
          message: err.toString().replaceFirst('Exception: ', ''),
          onRetry: _refreshAll,
        ),
      ),
      data: (profile) {
        final name = profile['name']?.toString() ?? 'Driver Partner';
        final phone = profile['phone_number']?.toString() ?? '';
        final fleet = profile['company_name']?.toString() ?? 'THE VAHAN Fleet';
        final dutyStr = (profile['duty_status'] ?? 'OFF_DUTY')
            .toString()
            .toUpperCase();
        final vStatus = (profile['verification_status'] ?? 'APPROVED')
            .toString()
            .toUpperCase();
        final score =
            ((profile['driver_score'] ?? profile['safety_score'] ?? 100) as num)
                .toInt();

        final trips = tripsAsync.valueOrNull ?? [];
        final activeTrips = trips
            .where((t) => t is Map && t['status'] == 'IN_PROGRESS')
            .length;
        final pendingTrips = trips
            .where(
              (t) =>
                  t is Map &&
                  (t['status'] == 'CREATED' ||
                      t['status'] == 'ASSIGNED' ||
                      t['status'] == 'ACCEPTED'),
            )
            .length;
        final completedTrips = trips
            .where((t) => t is Map && t['status'] == 'COMPLETED')
            .length;

        final wallet = walletAsync.valueOrNull ?? {};
        final balance =
            ((wallet['balance'] ?? wallet['net_balance'] ?? 0) as num)
                .toDouble();

        final expenses = expensesAsync.valueOrNull ?? [];
        final pendingReimbursement = expenses
            .where(
              (e) => [
                'SUBMITTED',
                'PENDING',
                'PENDING_REVIEW',
                'UNDER_REVIEW',
              ].contains((e['status'] ?? '').toString().toUpperCase()),
            )
            .fold<double>(
              0,
              (sum, e) => sum + ((e['amount'] ?? 0) as num).toDouble(),
            );

        final docs = docsAsync.valueOrNull ?? [];
        final expiryAlerts = docs.where((d) {
          if (d is! Map) return false;
          final exp = d['expiry_status']?.toString().toUpperCase();
          final v = d['verification_status']?.toString().toUpperCase();
          return exp == 'EXPIRED' || exp == 'EXPIRING_SOON' || v == 'REJECTED';
        }).length;

        return Scaffold(
          drawer: VahanNavigationDrawer(
            driverName: name,
            companyName: fleet,
            phoneNumber: phone,
            verificationStatus: vStatus,
            dutyStatus: dutyStr,
            onLogout: () => ref.read(authServiceProvider).logout(),
          ),
          appBar: AppBar(
            backgroundColor: Colors.white,
            surfaceTintColor: Colors.white,
            titleSpacing: 0,
            title: Row(
              children: [
                ClipRRect(
                  borderRadius: BorderRadius.circular(8),
                  child: Image.asset(
                    'assets/images/the_vahan_icon.png',
                    width: 30,
                    height: 30,
                    errorBuilder: (_, __, ___) => const Icon(
                      Icons.local_shipping_rounded,
                      color: AppColors.primary,
                    ),
                  ),
                ),
                const SizedBox(width: 10),
                const Expanded(
                  child: Text(
                    'THE VAHAN Driver',
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(fontWeight: FontWeight.w800, fontSize: 18),
                  ),
                ),
              ],
            ),
            actions: [
              IconButton(
                icon: Badge(
                  isLabelVisible: unreadCount > 0,
                  label: Text(unreadCount > 99 ? '99+' : '$unreadCount'),
                  child: const Icon(Icons.notifications_outlined),
                ),
                tooltip: 'Notifications',
                onPressed: () => context.push('/notifications'),
              ),
              IconButton(
                icon: const Icon(Icons.refresh_rounded),
                tooltip: 'Refresh',
                onPressed: _refreshAll,
              ),
            ],
          ),
          body: RefreshIndicator(
            onRefresh: () async => _refreshAll(),
            child: ListView(
              padding: const EdgeInsets.fromLTRB(16, 12, 16, 28),
              children: [
                if (_isOffline)
                  const InformationCard(
                    margin: EdgeInsets.only(bottom: 12),
                    borderColor: AppColors.warning,
                    child: Row(
                      children: [
                        Icon(Icons.wifi_off_rounded, color: AppColors.warning),
                        SizedBox(width: 10),
                        Expanded(
                          child: Text(
                            'Offline mode active — GPS points and expenses are safely queued.',
                            style: TextStyle(
                              fontSize: 12.5,
                              fontWeight: FontWeight.w600,
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
                if (expiryAlerts > 0)
                  InformationCard(
                    margin: const EdgeInsets.only(bottom: 12),
                    borderColor: AppColors.error.withValues(alpha: 0.4),
                    onTap: () => context.push('/documents'),
                    child: Row(
                      children: [
                        const Icon(
                          Icons.assignment_late_rounded,
                          color: AppColors.error,
                        ),
                        const SizedBox(width: 10),
                        Expanded(
                          child: Text(
                            '$expiryAlerts document compliance alert(s) need attention.',
                            style: const TextStyle(
                              fontWeight: FontWeight.w700,
                              fontSize: 13,
                              color: AppColors.error,
                            ),
                          ),
                          ),
                        const Icon(
                          Icons.chevron_right_rounded,
                          color: AppColors.error,
                        ),
                      ],
                    ),
                  ),

                // Hero Identity & Duty Card
                InformationCard(
                  gradient: AppColors.heroCardGradient,
                  margin: const EdgeInsets.only(bottom: 14),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        children: [
                          CircleAvatar(
                            radius: 26,
                            backgroundColor: Colors.white.withValues(
                              alpha: 0.2,
                            ),
                            child: Text(
                              name.isNotEmpty ? name[0].toUpperCase() : 'D',
                              style: const TextStyle(
                                color: Colors.white,
                                fontSize: 22,
                                fontWeight: FontWeight.w800,
                              ),
                            ),
                          ),
                          const SizedBox(width: 12),
                          Expanded(
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Text(
                                  name,
                                  maxLines: 1,
                                  overflow: TextOverflow.ellipsis,
                                  style: const TextStyle(
                                    color: Colors.white,
                                    fontSize: 17.5,
                                    fontWeight: FontWeight.w800,
                                  ),
                                ),
                                Text(
                                  '$fleet • $phone',
                                  maxLines: 1,
                                  overflow: TextOverflow.ellipsis,
                                  style: TextStyle(
                                    color: Colors.white.withValues(alpha: 0.85),
                                    fontSize: 12.5,
                                  ),
                                ),
                              ],
                            ),
                          ),
                          Container(
                            padding: const EdgeInsets.symmetric(
                              horizontal: 10,
                              vertical: 5,
                            ),
                            decoration: BoxDecoration(
                              color: Colors.white.withValues(alpha: 0.18),
                              borderRadius: BorderRadius.circular(16),
                            ),
                            child: Row(
                              children: [
                                const Icon(
                                  Icons.star_rounded,
                                  color: Colors.amberAccent,
                                  size: 16,
                                ),
                                const SizedBox(width: 4),
                                Text(
                                  '$score',
                                  style: const TextStyle(
                                    color: Colors.white,
                                    fontWeight: FontWeight.w800,
                                    fontSize: 13,
                                  ),
                                ),
                              ],
                            ),
                          ),
                        ],
                      ),
                      const SizedBox(height: 16),
                      Container(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 12,
                          vertical: 10,
                        ),
                        decoration: BoxDecoration(
                          color: Colors.white.withValues(alpha: 0.14),
                          borderRadius: BorderRadius.circular(14),
                        ),
                        child: Row(
                          children: [
                            Expanded(
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Text(
                                    'Duty: ${dutyStr.replaceAll('_', ' ')}',
                                    style: const TextStyle(
                                      color: Colors.white,
                                      fontWeight: FontWeight.w700,
                                      fontSize: 13.5,
                                    ),
                                  ),
                                  const SizedBox(height: 2),
                                  Text(
                                    _gpsTracking
                                        ? 'Live GPS: Streaming'
                                        : 'Live GPS: Standby (Off Duty)',
                                    style: TextStyle(
                                      color: Colors.white.withValues(
                                        alpha: 0.82,
                                      ),
                                      fontSize: 11.5,
                                    ),
                                  ),
                                ],
                              ),
                            ),
                            PopupMenuButton<String>(
                              onSelected: _changeDutyStatus,
                              itemBuilder: (_) => const [
                                PopupMenuItem(
                                  value: 'ON_DUTY',
                                  child: Text('Start / Resume Duty'),
                                ),
                                PopupMenuItem(
                                  value: 'ON_BREAK',
                                  child: Text('Take Break'),
                                ),
                                PopupMenuItem(
                                  value: 'OFF_DUTY',
                                  child: Text('End Duty'),
                                ),
                              ],
                              child: Container(
                                padding: const EdgeInsets.symmetric(
                                  horizontal: 12,
                                  vertical: 7,
                                ),
                                decoration: BoxDecoration(
                                  color: Colors.white,
                                  borderRadius: BorderRadius.circular(10),
                                ),
                                child: const Row(
                                  children: [
                                    Text(
                                      'Switch',
                                      style: TextStyle(
                                        color: AppColors.primaryDark,
                                        fontWeight: FontWeight.w700,
                                        fontSize: 12.5,
                                      ),
                                    ),
                                    Icon(
                                      Icons.arrow_drop_down,
                                      size: 18,
                                      color: AppColors.primaryDark,
                                    ),
                                  ],
                                ),
                              ),
                            ),
                          ],
                        ),
                      ),
                    ],
                  ),
                ),

                // KPI Summary Row
                Row(
                  children: [
                    Expanded(
                      child: _MetricTile(
                        label: 'Today Trips',
                        value:
                            '${activeTrips + pendingTrips}/$completedTrips done',
                        icon: Icons.route_rounded,
                        onTap: () => context.go('/trips'),
                      ),
                    ),
                    const SizedBox(width: 10),
                    Expanded(
                      child: _MetricTile(
                        label: 'Wallet / Claims',
                        value:
                            '₹${balance.toStringAsFixed(0)} / ₹${pendingReimbursement.toStringAsFixed(0)}',
                        icon: Icons.account_balance_wallet_rounded,
                        onTap: () => context.go('/wallet'),
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 14),

                // Emergency SOS Card
                InformationCard(
                  gradient: AppColors.dangerGradient,
                  margin: const EdgeInsets.only(bottom: 14),
                  onTap: () => context.push('/emergency'),
                  child: const Row(
                    children: [
                      Icon(
                        Icons.warning_amber_rounded,
                        color: Colors.white,
                        size: 32,
                      ),
                      SizedBox(width: 12),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              'EMERGENCY SOS & BREAKDOWNS',
                              style: TextStyle(
                                color: Colors.white,
                                fontWeight: FontWeight.w800,
                                fontSize: 14.5,
                              ),
                            ),
                            Text(
                              'Instant dispatch alert & live vehicle breakdown support',
                              style: TextStyle(
                                color: Colors.white70,
                                fontSize: 12,
                              ),
                            ),
                          ],
                        ),
                      ),
                      Icon(Icons.chevron_right_rounded, color: Colors.white),
                    ],
                  ),
                ),

                // Assigned Vehicle Card
                vehicleAsync.when(
                  loading: () => const SizedBox.shrink(),
                  error: (_, __) => const InformationCard(
                    margin: EdgeInsets.only(bottom: 14),
                    child: Row(
                      children: [
                        Icon(
                          Icons.local_shipping_outlined,
                          color: AppColors.coolGray,
                        ),
                        SizedBox(width: 12),
                        Expanded(
                          child: Text(
                            'No vehicle currently assigned. Contact dispatch if needed.',
                            style: TextStyle(
                              fontSize: 13,
                              color: AppColors.coolGray,
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
                  data: (veh) => Padding(
                    padding: const EdgeInsets.only(bottom: 14),
                    child: VehicleCard(
                      registrationNumber:
                          veh['registration_number']?.toString() ??
                          'Assigned Vehicle',
                      makeModel:
                          '${veh['make'] ?? veh['brand'] ?? ''} ${veh['model'] ?? ''}'
                              .trim(),
                      status: veh['status']?.toString() ?? 'ACTIVE',
                      fuelType: veh['fuel_type']?.toString(),
                      onTap: () => context.push('/vehicle'),
                    ),
                  ),
                ),

                // Quick Actions Grid
                const Text(
                  'Quick Actions',
                  style: TextStyle(
                    fontSize: 16,
                    fontWeight: FontWeight.w800,
                    color: AppColors.ink,
                  ),
                ),
                const SizedBox(height: 10),
                GridView.count(
                  crossAxisCount: 3,
                  shrinkWrap: true,
                  physics: const NeverScrollableScrollPhysics(),
                  mainAxisSpacing: 10,
                  crossAxisSpacing: 10,
                  childAspectRatio: 1.15,
                  children: [
                    _QuickTile(
                      icon: Icons.add_a_photo_rounded,
                      label: 'Add Expense',
                      onTap: () => context.push('/expense/create'),
                    ),
                    _QuickTile(
                      icon: Icons.fact_check_outlined,
                      label: 'Inspection',
                      onTap: () => context.push('/inspection'),
                    ),
                    _QuickTile(
                      icon: Icons.folder_shared_outlined,
                      label: 'Documents',
                      onTap: () => context.push('/documents'),
                    ),
                    _QuickTile(
                      icon: Icons.support_agent_rounded,
                      label: 'Support',
                      onTap: () => context.push('/support'),
                    ),
                    _QuickTile(
                      icon: Icons.build_circle_outlined,
                      label: 'Breakdown',
                      onTap: () => context.push('/emergency'),
                    ),
                    _QuickTile(
                      icon: Icons.person_outline_rounded,
                      label: 'Profile',
                      onTap: () => context.push('/profile'),
                    ),
                  ],
                ),
                const SizedBox(height: 18),

                // Today's Trips
                Row(
                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                  children: [
                    const Text(
                      "Today's Trips",
                      style: TextStyle(
                        fontSize: 16,
                        fontWeight: FontWeight.w800,
                        color: AppColors.ink,
                      ),
                    ),
                    TextButton(
                      onPressed: () => context.go('/trips'),
                      child: const Text('All Trips'),
                    ),
                  ],
                ),
                const SizedBox(height: 6),
                tripsAsync.when(
                  loading: () =>
                      const LoadingState(message: 'Loading assigned trips...'),
                  error: (err, _) => ErrorState(
                    message: err.toString().replaceFirst('Exception: ', ''),
                    onRetry: () => ref.invalidate(todayTripsProvider),
                  ),
                  data: (tripsList) {
                    if (tripsList.isEmpty) {
                      return const EmptyState(
                        icon: Icons.route_outlined,
                        title: 'No Trips Assigned Today',
                        subtitle: 'Your dispatch queue is clear right now.',
                      );
                    }
                    return Column(
                      children: tripsList.whereType<Map>().map((trip) {
                        return TripCard(
                          tripCode:
                              trip['trip_id']?.toString() ??
                              'TRIP-${trip['id']}',
                          origin:
                              trip['origin_location']?.toString() ?? 'Pickup',
                          destination:
                              trip['destination_location']?.toString() ??
                              'Drop-off',
                          status: trip['status']?.toString() ?? 'CREATED',
                          distanceKm: (trip['planned_distance'] as num?)
                              ?.toDouble(),
                          onTap: () => context.push('/trip/${trip['id']}'),
                        );
                      }).toList(),
                    );
                  },
                ),
              ],
            ),
          ),
        );
      },
    );
  }
}

class _MetricTile extends StatelessWidget {
  const _MetricTile({
    required this.label,
    required this.value,
    required this.icon,
    required this.onTap,
  });

  final String label;
  final String value;
  final IconData icon;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return InformationCard(
      onTap: onTap,
      padding: const EdgeInsets.all(12),
      child: Row(
        children: [
          Container(
            padding: const EdgeInsets.all(8),
            decoration: BoxDecoration(
              color: AppColors.mutedGreen,
              borderRadius: BorderRadius.circular(10),
            ),
            child: Icon(icon, color: AppColors.primaryDark, size: 20),
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  label,
                  style: const TextStyle(
                    fontSize: 11.5,
                    color: AppColors.coolGray,
                  ),
                ),
                Text(
                  value,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(
                    fontSize: 13.5,
                    fontWeight: FontWeight.w800,
                    color: AppColors.ink,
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

class _QuickTile extends StatelessWidget {
  const _QuickTile({
    required this.icon,
    required this.label,
    required this.onTap,
  });
  final IconData icon;
  final String label;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return InformationCard(
      onTap: onTap,
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 12),
      child: Column(
        mainAxisAlignment: MainAxisAlignment.center,
        children: [
          Container(
            padding: const EdgeInsets.all(9),
            decoration: BoxDecoration(
              color: AppColors.mutedGreen,
              borderRadius: BorderRadius.circular(12),
            ),
            child: Icon(icon, color: AppColors.primaryDark, size: 22),
          ),
          const SizedBox(height: 8),
          Text(
            label,
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
            textAlign: TextAlign.center,
            style: const TextStyle(
              fontSize: 12,
              fontWeight: FontWeight.w700,
              color: AppColors.ink,
            ),
          ),
        ],
      ),
    );
  }
}
