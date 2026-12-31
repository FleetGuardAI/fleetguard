import 'dart:async';
import 'dart:io';
import 'dart:typed_data';

import 'package:cached_network_image/cached_network_image.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:image_picker/image_picker.dart';
import 'package:intl/intl.dart';
import 'package:just_audio/just_audio.dart';
import 'package:path_provider/path_provider.dart';
import 'package:url_launcher/url_launcher.dart';
import '../../../core/network/api_client.dart';
import '../../../core/services/auth_service.dart';
import '../../../core/theme/app_colors.dart';
import '../../../core/widgets/error_state_widget.dart';
import '../../../core/widgets/skeleton_loader.dart';
import '../../../core/widgets/vahan_components.dart';
import '../../navigation/presentation/screens/scaffold_with_nav_bar.dart';
import '../../notifications/presentation/screens/notifications_screen.dart';
import '../../trip/data/trip_repository.dart';
import '../../trip/presentation/screens/trip_detail_screen.dart';
import '../data/today_repository.dart';
import '../models/today_feed_models.dart';
import '../state/today_feed_provider.dart';

enum BriefingAudioStatus { idle, loading, playing, paused, error }

abstract class BriefingAudioPlayer {
  Stream<bool> get playingStream;
  Stream<void> get completedStream;
  Future<void> loadBytes(Uint8List bytes);
  Future<void> play();
  Future<void> pause();
  Future<void> dispose();
}

class _JustAudioBriefingPlayer implements BriefingAudioPlayer {
  final AudioPlayer _player = AudioPlayer();
  final StreamController<void> _completedController =
      StreamController<void>.broadcast();
  late final StreamSubscription<PlayerState> _stateSub;
  File? _tempFile;

  _JustAudioBriefingPlayer() {
    _stateSub = _player.playerStateStream.listen((state) {
      if (state.processingState == ProcessingState.completed) {
        _completedController.add(null);
      }
    });
  }

  @override
  Stream<bool> get playingStream => _player.playingStream;

  @override
  Stream<void> get completedStream => _completedController.stream;

  @override
  Future<void> loadBytes(Uint8List bytes) async {
    final tempDir = await getTemporaryDirectory();
    final file = File('${tempDir.path}/fleetguard_morning_briefing.mp3');
    await file.writeAsBytes(bytes, flush: true);
    _tempFile = file;
    await _player.setFilePath(file.path);
  }

  @override
  Future<void> play() => _player.play();

  @override
  Future<void> pause() => _player.pause();

  @override
  Future<void> dispose() async {
    await _stateSub.cancel();
    await _completedController.close();
    await _player.dispose();
    final file = _tempFile;
    if (file != null && await file.exists()) {
      try {
        await file.delete();
      } catch (_) {}
    }
  }
}

class TodayScreen extends ConsumerStatefulWidget {
  const TodayScreen({super.key, this.audioPlayer});

  final BriefingAudioPlayer? audioPlayer;

  @override
  ConsumerState<TodayScreen> createState() => _TodayScreenState();
}

class _TodayScreenState extends ConsumerState<TodayScreen> {
  final Set<String> _inFlightIds = <String>{};
  bool _openingTrip = false;

  late final BriefingAudioPlayer _audioPlayer;
  late final bool _ownsAudioPlayer;
  StreamSubscription<bool>? _playingSub;
  StreamSubscription<void>? _completedSub;
  BriefingAudioStatus _audioStatus = BriefingAudioStatus.idle;
  final ValueNotifier<BriefingAudioStatus> _audioStatusNotifier =
      ValueNotifier<BriefingAudioStatus>(BriefingAudioStatus.idle);
  bool _audioLoaded = false;
  bool _isBriefingSheetOpen = false;

  void _setAudioStatus(BriefingAudioStatus next) {
    _audioStatusNotifier.value = next;
    setState(() => _audioStatus = next);
  }

  @override
  void initState() {
    super.initState();
    _ownsAudioPlayer = widget.audioPlayer == null;
    _audioPlayer = widget.audioPlayer ?? _JustAudioBriefingPlayer();
    _playingSub = _audioPlayer.playingStream.listen((isPlaying) {
      if (!mounted) return;
      if (_audioStatus == BriefingAudioStatus.loading) return;
      _setAudioStatus(
        isPlaying
            ? BriefingAudioStatus.playing
            : (_audioLoaded ? BriefingAudioStatus.paused : BriefingAudioStatus.idle),
      );
    });
    _completedSub = _audioPlayer.completedStream.listen((_) {
      if (!mounted) return;
      _setAudioStatus(BriefingAudioStatus.idle);
    });
  }

  @override
  void dispose() {
    _playingSub?.cancel();
    _completedSub?.cancel();
    _audioStatusNotifier.dispose();
    if (_ownsAudioPlayer) {
      unawaited(_audioPlayer.dispose());
    }
    super.dispose();
  }

  String _formatInr(int amount) {
    return NumberFormat.currency(
      locale: 'en_IN',
      symbol: '₹',
      decimalDigits: 0,
    ).format(amount);
  }

  Future<void> _showBriefingTranscriptSheet(TodaySummary summary) async {
    if (!mounted || _isBriefingSheetOpen) return;
    _isBriefingSheetOpen = true;
    unawaited(
      ref.read(morningBriefingProvider.notifier).loadBriefing(refresh: true),
    );
    ref.read(vahanFabHiddenProvider.notifier).state = true;
    try {
      await showModalBottomSheet<void>(
        context: context,
        isScrollControlled: true,
        useRootNavigator: true,
        builder: (ctx) => _MorningBriefingSheet(
          previewText: summary.briefingPreviewText,
          hasAudio: summary.briefingAudioUrl?.trim().isNotEmpty ?? false,
          audioStatusListenable: _audioStatusNotifier,
          onToggleAudio: () =>
              _handleBriefingAudioTap(summary, openSheetOnFallback: false),
          onAskVahan: () {
            Navigator.of(ctx).pop();
            if (mounted) {
              context.push('/copilot');
            }
          },
        ),
      );
    } finally {
      _isBriefingSheetOpen = false;
      if (mounted) {
        ref.read(vahanFabHiddenProvider.notifier).state = false;
      }
    }
  }

  Future<void> _handleBriefingAudioTap(
    TodaySummary summary, {
    bool openSheetOnFallback = true,
  }) async {
    if (_audioStatus == BriefingAudioStatus.loading) return;

    final audioUrl = summary.briefingAudioUrl?.trim();
    if (audioUrl == null || audioUrl.isEmpty) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text('Audio unavailable right now — showing text briefing'),
          ),
        );
      }
      if (openSheetOnFallback) {
        await _showBriefingTranscriptSheet(summary);
      }
      return;
    }

    if (_audioStatus == BriefingAudioStatus.playing) {
      await _audioPlayer.pause();
      if (mounted) {
        _setAudioStatus(BriefingAudioStatus.paused);
      }
      return;
    }

    if (_audioLoaded) {
      _setAudioStatus(BriefingAudioStatus.playing);
      await _audioPlayer.play();
      return;
    }

    _setAudioStatus(BriefingAudioStatus.loading);
    ref.read(morningBriefingProvider.notifier).setAudioLoading(true);
    try {
      final bytes = await ref
          .read(todayRepositoryProvider)
          .fetchMorningBriefingAudioBytes(lang: 'hinglish');
      await _audioPlayer.loadBytes(bytes);
      _audioLoaded = true;
      if (mounted) {
        _setAudioStatus(BriefingAudioStatus.playing);
        ref.read(morningBriefingProvider.notifier).setAudioLoading(false);
      }
      await _audioPlayer.play();
    } catch (_) {
      _audioLoaded = false;
      if (!mounted) return;
      _setAudioStatus(BriefingAudioStatus.error);
      ref.read(morningBriefingProvider.notifier).setAudioLoading(false);
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Audio unavailable right now — showing text briefing'),
        ),
      );
      if (openSheetOnFallback) {
        await _showBriefingTranscriptSheet(summary);
      }
    }
  }

  Future<void> _callPhone(String? phone) async {
    final cleaned = phone?.trim() ?? '';
    if (cleaned.isEmpty) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Driver phone number not available.')),
        );
      }
      return;
    }
    final uri = Uri(scheme: 'tel', path: cleaned);
    if (await canLaunchUrl(uri)) {
      await launchUrl(uri);
    } else if (mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Cannot open dialer for $cleaned')),
      );
    }
  }

  Future<void> _launchWhatsAppSlip(TodayActionCard card) async {
    final rawPhone = (card.driverPhone ?? '').replaceAll(RegExp(r'[^0-9]'), '');
    final msg = Uri.encodeComponent(
      'THE VAHAN Settlement Approved\n'
      '${card.title}\n'
      '${card.explanation}',
    );
    final urlStr = rawPhone.isNotEmpty
        ? 'https://wa.me/$rawPhone?text=$msg'
        : 'https://wa.me/?text=$msg';
    final uri = Uri.parse(urlStr);
    if (await canLaunchUrl(uri)) {
      await launchUrl(uri, mode: LaunchMode.externalApplication);
    }
  }

  Future<void> _handleAction(
    TodayActionCard card,
    String decision, {
    bool callAfter = false,
    bool sendWhatsAppAfter = false,
  }) async {
    if (_inFlightIds.contains(card.id)) return;
    setState(() => _inFlightIds.add(card.id));

    final errMsg = await ref
        .read(todayFeedProvider.notifier)
        .resolveCard(card: card, decision: decision);

    if (mounted) {
      setState(() => _inFlightIds.remove(card.id));
      if (errMsg != null) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text('Action failed: $errMsg'),
            backgroundColor: AppColors.statusRed,
          ),
        );
        return;
      }
    }

    if (callAfter && card.driverPhone != null && card.driverPhone!.isNotEmpty) {
      await _callPhone(card.driverPhone);
    }
    if (sendWhatsAppAfter) {
      await _launchWhatsAppSlip(card);
    }
  }

  Future<void> _showComplianceRenewSheet(TodayActionCard card) async {
    if (!mounted) return;
    ref.read(vahanFabHiddenProvider.notifier).state = true;
    try {
      await showModalBottomSheet<void>(
        context: context,
        isScrollControlled: true,
        useRootNavigator: true,
        builder: (ctx) => _ComplianceRenewSheet(card: card),
      );
    } finally {
      if (mounted) {
        ref.read(vahanFabHiddenProvider.notifier).state = false;
      }
    }
  }

  Future<void> _handleComplianceSnooze(TodayActionCard card) async {
    if (_inFlightIds.contains(card.id)) return;
    setState(() => _inFlightIds.add(card.id));

    final errMsg = await ref
        .read(todayFeedProvider.notifier)
        .snoozeCompliance(card: card, days: 3);

    if (mounted) {
      setState(() => _inFlightIds.remove(card.id));
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            errMsg != null
                ? 'Snooze failed: $errMsg'
                : 'Reminder snoozed for 3 days',
          ),
          backgroundColor: errMsg != null ? AppColors.statusRed : null,
        ),
      );
    }
  }

  void _showEvidencePreview(String evidenceUrl, String title) {
    showDialog(
      context: context,
      builder: (ctx) => Dialog(
        insetPadding: const EdgeInsets.all(16),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            AppBar(
              title: Text(
                title,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: const TextStyle(fontSize: 15),
              ),
              automaticallyImplyLeading: false,
              actions: [
                IconButton(
                  icon: const Icon(Icons.close_rounded),
                  onPressed: () => Navigator.of(ctx).pop(),
                ),
              ],
            ),
            ConstrainedBox(
              constraints: const BoxConstraints(maxHeight: 420),
              child: InteractiveViewer(
                child: CachedNetworkImage(
                  imageUrl: evidenceUrl,
                  fit: BoxFit.contain,
                  placeholder: (_, __) => const Padding(
                    padding: EdgeInsets.all(32),
                    child: CircularProgressIndicator(),
                  ),
                  errorWidget: (_, __, ___) => const Padding(
                    padding: EdgeInsets.all(32),
                    child: Icon(Icons.broken_image_outlined, size: 48),
                  ),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Future<void> _openTripDetail(ActiveTripPreview preview) async {
    if (_openingTrip) return;
    final parsedId = int.tryParse(preview.tripId);
    if (parsedId == null) {
      context.go('/trips');
      return;
    }
    setState(() => _openingTrip = true);
    try {
      final trip =
          await ref.read(ownerTripRepositoryProvider).getTripDetail(parsedId);
      if (!mounted) return;
      await Navigator.of(context).push(
        MaterialPageRoute(builder: (_) => TripDetailScreen(trip: trip)),
      );
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(ApiException.fromDio(e).message),
            backgroundColor: AppColors.statusRed,
          ),
        );
      }
    } finally {
      if (mounted) setState(() => _openingTrip = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    ref.listen(morningBriefingProvider, (_, __) {});
    final feedAsync = ref.watch(todayFeedProvider);
    final profile = ref.watch(userProfileProvider).valueOrNull;
    final unread = ref.watch(unreadNotificationsCountProvider).valueOrNull ?? 0;
    final isDark = Theme.of(context).brightness == Brightness.dark;

    final companyName = profile?.companyName?.isNotEmpty == true
        ? profile!.companyName!
        : 'THE VAHAN';
    final ownerInitial =
        (profile?.fullName.isNotEmpty ?? false) ? profile!.fullName[0].toUpperCase() : 'O';

    return Scaffold(
      body: RefreshIndicator(
        color: AppColors.primary,
        onRefresh: () => ref.read(todayFeedProvider.notifier).refresh(),
        child: CustomScrollView(
          physics: const AlwaysScrollableScrollPhysics(),
          slivers: [
            SliverAppBar(
              pinned: true,
              elevation: 0,
              backgroundColor: isDark
                  ? AppColors.darkCardBackground
                  : AppColors.lightCardBackground,
              title: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Text(
                    'Today',
                    style: TextStyle(fontWeight: FontWeight.w800, fontSize: 20),
                  ),
                  Text(
                    companyName,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: Theme.of(context).textTheme.bodySmall,
                  ),
                ],
              ),
              actions: [
                Stack(
                  alignment: Alignment.center,
                  children: [
                    IconButton(
                      icon: const Icon(Icons.notifications_none_rounded),
                      tooltip: 'Notifications',
                      onPressed: () => context.push('/notifications'),
                    ),
                    if (unread > 0)
                      Positioned(
                        right: 8,
                        top: 8,
                        child: Container(
                          padding: const EdgeInsets.symmetric(
                              horizontal: 5, vertical: 1),
                          decoration: BoxDecoration(
                            color: AppColors.statusRed,
                            borderRadius: BorderRadius.circular(10),
                          ),
                          child: Text(
                            unread > 9 ? '9+' : '$unread',
                            style: const TextStyle(
                              color: Colors.white,
                              fontSize: 10,
                              fontWeight: FontWeight.w800,
                            ),
                          ),
                        ),
                      ),
                  ],
                ),
                Padding(
                  padding: const EdgeInsets.only(right: 12),
                  child: InkWell(
                    onTap: () => context.push('/profile'),
                    borderRadius: BorderRadius.circular(20),
                    child: CircleAvatar(
                      radius: 16,
                      backgroundColor: AppColors.primary.withValues(alpha: 0.14),
                      child: Text(
                        ownerInitial,
                        style: const TextStyle(
                          color: AppColors.primary,
                          fontWeight: FontWeight.w800,
                          fontSize: 14,
                        ),
                      ),
                    ),
                  ),
                ),
              ],
            ),
            if (_openingTrip)
              const SliverToBoxAdapter(
                child: LinearProgressIndicator(minHeight: 2),
              ),
            feedAsync.when(
              loading: () => SliverPadding(
                padding: const EdgeInsets.fromLTRB(16, 16, 16, 100),
                sliver: SliverList(
                  delegate: SliverChildListDelegate(const [
                    SkeletonLoader(height: 145, borderRadius: 18),
                    SizedBox(height: 18),
                    SkeletonLoader(height: 130, borderRadius: 18),
                    SizedBox(height: 12),
                    SkeletonLoader(height: 130, borderRadius: 18),
                  ]),
                ),
              ),
              error: (err, _) => SliverFillRemaining(
                hasScrollBody: false,
                child: ErrorStateWidget(
                  message: ApiException.fromDio(err).message,
                  onRetry: () => ref.read(todayFeedProvider.notifier).load(),
                ),
              ),
              data: (feed) => SliverPadding(
                padding: const EdgeInsets.fromLTRB(16, 14, 16, 110),
                sliver: SliverList(
                  delegate: SliverChildListDelegate([
                    if (feed.isFromCache)
                      Padding(
                        padding: const EdgeInsets.only(bottom: 10),
                        child: Text(
                          'Showing cached snapshot — pull down to refresh.',
                          style: Theme.of(context).textTheme.bodySmall?.copyWith(
                                color: AppColors.statusAmber,
                                fontWeight: FontWeight.w600,
                              ),
                        ),
                      ),

                    // ZONE 1 — 3-Second Pulse Header
                    _buildPulseHeader(context, feed.summary, isDark),
                    const SizedBox(height: 22),

                    // ZONE 2 — Action Cards Feed (NEEDS YOUR DECISION)
                    Row(
                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                      children: [
                        Text(
                          'NEEDS YOUR DECISION',
                          style: Theme.of(context)
                              .textTheme
                              .labelLarge
                              ?.copyWith(
                                fontSize: 12,
                                letterSpacing: 0.9,
                                fontWeight: FontWeight.w800,
                                color: AppColors.coolGray,
                              ),
                        ),
                        if (feed.actionCards.isNotEmpty)
                          VahanStatusBadge(
                            label: '${feed.actionCards.length} pending',
                            color: AppColors.statusRed,
                          ),
                      ],
                    ),
                    const SizedBox(height: 10),
                    if (feed.actionCards.isEmpty)
                      _buildAllClearCard(context)
                    else
                      for (final card in feed.actionCards) ...[
                        _buildActionCard(context, card, isDark),
                        const SizedBox(height: 12),
                      ],

                    const SizedBox(height: 18),

                    // ZONE 3 — Active Trips Strip
                    Row(
                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                      children: [
                        Text(
                          'ACTIVE TRIPS',
                          style: Theme.of(context)
                              .textTheme
                              .labelLarge
                              ?.copyWith(
                                fontSize: 12,
                                letterSpacing: 0.9,
                                fontWeight: FontWeight.w800,
                                color: AppColors.coolGray,
                              ),
                        ),
                        TextButton(
                          onPressed: () => context.go('/trips'),
                          child: const Text('View All'),
                        ),
                      ],
                    ),
                    const SizedBox(height: 6),
                    _buildActiveTripsStrip(
                      context,
                      feed.activeTripsPreview,
                      isDark,
                    ),
                  ]),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildPulseHeader(
    BuildContext context,
    TodaySummary summary,
    bool isDark,
  ) {
    final pendingColor =
        summary.pendingCount > 0 ? AppColors.statusRed : AppColors.statusGreen;

    return Column(
      children: [
        // Morning Briefing Play Strip
        VahanCard(
          onTap: () => _handleBriefingAudioTap(summary),
          backgroundColor: isDark ? AppColors.darkCardBackground : AppColors.softGreenTint,
          borderColor: AppColors.primary.withValues(alpha: 0.28),
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
          child: Row(
            children: [
              InkWell(
                key: const Key('briefing_play_button'),
                onTap: () => _handleBriefingAudioTap(summary),
                borderRadius: BorderRadius.circular(20),
                child: Container(
                  width: 38,
                  height: 38,
                  decoration: const BoxDecoration(
                    color: AppColors.primary,
                    shape: BoxShape.circle,
                  ),
                  child: _audioStatus == BriefingAudioStatus.loading
                      ? const Padding(
                          padding: EdgeInsets.all(10),
                          child: CircularProgressIndicator(
                            strokeWidth: 2.2,
                            color: Colors.white,
                          ),
                        )
                      : Icon(
                          _audioStatus == BriefingAudioStatus.playing
                              ? Icons.pause_rounded
                              : Icons.play_arrow_rounded,
                          color: Colors.white,
                          size: 24,
                        ),
                ),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      _audioStatus == BriefingAudioStatus.playing
                          ? 'Playing Morning Brief...'
                          : (summary.briefingAudioUrl != null
                              ? 'Morning Audio Brief'
                              : 'Vahan Morning Brief'),
                      style: const TextStyle(
                        fontWeight: FontWeight.w800,
                        fontSize: 13,
                        color: AppColors.primary,
                      ),
                    ),
                    const SizedBox(height: 2),
                    Text(
                      summary.briefingPreviewText,
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: Theme.of(context).textTheme.bodySmall?.copyWith(
                            fontSize: 12,
                            fontWeight: FontWeight.w600,
                          ),
                    ),
                  ],
                ),
              ),
              const SizedBox(width: 8),
              ActionChip(
                key: const Key('briefing_read_button'),
                avatar: const Icon(
                  Icons.article_outlined,
                  size: 16,
                  color: AppColors.primary,
                ),
                label: const Text(
                  'Read',
                  style: TextStyle(
                    fontSize: 11,
                    fontWeight: FontWeight.w700,
                    color: AppColors.primary,
                  ),
                ),
                backgroundColor: Colors.white.withValues(alpha: 0.85),
                side: BorderSide(color: AppColors.primary.withValues(alpha: 0.25)),
                onPressed: () => _showBriefingTranscriptSheet(summary),
              ),
            ],
          ),
        ),
        const SizedBox(height: 10),

        // Single row of 3 counters
        Row(
          children: [
            Expanded(
              child: _PulseCounterTile(
                label: 'Leaks Caught',
                value: _formatInr(summary.leaksCaughtMtdInr),
                valueColor: AppColors.statusGreen,
              ),
            ),
            const SizedBox(width: 8),
            Expanded(
              child: _PulseCounterTile(
                label: 'Needs Action',
                value: '${summary.pendingCount}',
                valueColor: pendingColor,
              ),
            ),
            const SizedBox(width: 8),
            Expanded(
              child: _PulseCounterTile(
                label: 'Running',
                value: '${summary.activeTrucks}/${summary.totalTrucks}',
                valueColor: AppColors.primary,
              ),
            ),
          ],
        ),
      ],
    );
  }

  Widget _buildAllClearCard(BuildContext context) {
    return VahanCard(
      backgroundColor: AppColors.softGreenTint,
      borderColor: AppColors.statusGreen.withValues(alpha: 0.4),
      padding: const EdgeInsets.all(18),
      child: const Row(
        children: [
          Icon(
            Icons.verified_rounded,
            color: AppColors.statusGreen,
            size: 28,
          ),
          SizedBox(width: 12),
          Expanded(
            child: Text(
              'All clear. No cash leaks or pending bills right now.',
              style: TextStyle(
                color: AppColors.primaryDark,
                fontWeight: FontWeight.w700,
                fontSize: 14,
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildActionCard(
    BuildContext context,
    TodayActionCard card,
    bool isDark,
  ) {
    final Color accent;
    final String badgeLabel;
    switch (card.cardType) {
      case 'FUEL_LEAK':
        accent = AppColors.statusRed;
        badgeLabel = 'FUEL CHECK';
        break;
      case 'GPS_DROPOUT':
        accent = AppColors.statusAmber;
        badgeLabel = 'GPS ALERT';
        break;
      case 'COMPLIANCE_EXPIRY':
        final days = card.daysRemaining;
        if (days != null && days < 0) {
          accent = AppColors.statusRed;
          final absDays = days.abs();
          badgeLabel = 'EXPIRED $absDays ${absDays == 1 ? 'DAY' : 'DAYS'} AGO';
        } else if (days != null && days <= 3) {
          accent = AppColors.statusRed;
          badgeLabel = days == 0
              ? 'EXPIRES TODAY'
              : 'DUE IN $days ${days == 1 ? 'DAY' : 'DAYS'}';
        } else {
          accent = AppColors.statusAmber;
          final rem = days ?? 15;
          badgeLabel = 'EXPIRING IN $rem ${rem == 1 ? 'DAY' : 'DAYS'}';
        }
        break;
      case 'SETTLEMENT_READY':
      default:
        accent = AppColors.statusGreen;
        badgeLabel = 'SETTLEMENT';
        break;
    }

    final busy = _inFlightIds.contains(card.id);

    return Container(
      decoration: BoxDecoration(
        color: isDark ? AppColors.darkCardBackground : AppColors.lightCardBackground,
        borderRadius: BorderRadius.circular(AppRadii.lg),
        border: Border.all(
          color: isDark ? AppColors.darkBorder : AppColors.lightBorder,
        ),
        boxShadow: isDark
            ? null
            : [
                BoxShadow(
                  color: Colors.black.withValues(alpha: 0.03),
                  blurRadius: 10,
                  offset: const Offset(0, 4),
                ),
              ],
      ),
      child: ClipRRect(
        borderRadius: BorderRadius.circular(AppRadii.lg),
        child: IntrinsicHeight(
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Container(width: 5, color: accent),
              Expanded(
                child: Padding(
                  padding: const EdgeInsets.all(14),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        children: [
                          VahanStatusBadge(label: badgeLabel, color: accent),
                          const Spacer(),
                          if (card.rupeeImpact > 0)
                            Text(
                              _formatInr(card.rupeeImpact),
                              style: TextStyle(
                                color: accent,
                                fontWeight: FontWeight.w800,
                                fontSize: 15,
                              ),
                            ),
                        ],
                      ),
                      const SizedBox(height: 8),
                      Row(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Expanded(
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Text(
                                  card.title,
                                  style: const TextStyle(
                                    fontWeight: FontWeight.w800,
                                    fontSize: 15,
                                  ),
                                ),
                                const SizedBox(height: 4),
                                Text(
                                  card.explanation,
                                  maxLines: 3,
                                  overflow: TextOverflow.ellipsis,
                                  style: Theme.of(context).textTheme.bodySmall?.copyWith(
                                        fontSize: 13,
                                        height: 1.35,
                                      ),
                                ),
                              ],
                            ),
                          ),
                          if (card.evidenceUrl != null &&
                              card.evidenceUrl!.isNotEmpty) ...[
                            const SizedBox(width: 10),
                            GestureDetector(
                              onTap: () => _showEvidencePreview(
                                card.evidenceUrl!,
                                card.title,
                              ),
                              child: ClipRRect(
                                borderRadius: BorderRadius.circular(10),
                                child: CachedNetworkImage(
                                  imageUrl: card.evidenceUrl!,
                                  width: 58,
                                  height: 58,
                                  fit: BoxFit.cover,
                                  placeholder: (_, __) => Container(
                                    width: 58,
                                    height: 58,
                                    color: Colors.grey.shade200,
                                    child: const Icon(Icons.receipt_long, size: 22),
                                  ),
                                  errorWidget: (_, __, ___) => Container(
                                    width: 58,
                                    height: 58,
                                    color: Colors.grey.shade200,
                                    child: const Icon(Icons.receipt_long, size: 22),
                                  ),
                                ),
                              ),
                            ),
                          ],
                        ],
                      ),
                      const SizedBox(height: 12),
                      _buildCardButtons(card, busy),
                    ],
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _buildCardButtons(TodayActionCard card, bool busy) {
    if (card.cardType == 'FUEL_LEAK') {
      return Row(
        children: [
          Expanded(
            child: OutlinedButton.icon(
              style: OutlinedButton.styleFrom(
                foregroundColor: AppColors.statusRed,
                side: const BorderSide(color: AppColors.statusRed),
                padding: const EdgeInsets.symmetric(vertical: 10),
              ),
              onPressed: busy
                  ? null
                  : () => _handleAction(card, 'HOLD', callAfter: true),
              icon: const Icon(Icons.pause_circle_outline_rounded, size: 18),
              label: const Text('Hold & Call'),
            ),
          ),
          const SizedBox(width: 10),
          Expanded(
            child: ElevatedButton.icon(
              style: ElevatedButton.styleFrom(
                backgroundColor: AppColors.primary,
                foregroundColor: Colors.white,
                padding: const EdgeInsets.symmetric(vertical: 10),
              ),
              onPressed: busy ? null : () => _handleAction(card, 'APPROVE'),
              icon: const Icon(Icons.check_rounded, size: 18),
              label: const Text('Approve'),
            ),
          ),
        ],
      );
    }

    if (card.cardType == 'GPS_DROPOUT') {
      return Row(
        children: [
          Expanded(
            child: OutlinedButton.icon(
              style: OutlinedButton.styleFrom(
                foregroundColor: AppColors.statusAmber,
                side: const BorderSide(color: AppColors.statusAmber),
                padding: const EdgeInsets.symmetric(vertical: 10),
              ),
              onPressed: busy ? null : () => _callPhone(card.driverPhone),
              icon: const Icon(Icons.call_rounded, size: 18),
              label: const Text('Call Driver'),
            ),
          ),
          const SizedBox(width: 10),
          Expanded(
            child: OutlinedButton.icon(
              style: OutlinedButton.styleFrom(
                padding: const EdgeInsets.symmetric(vertical: 10),
              ),
              onPressed:
                  busy ? null : () => _handleAction(card, 'ACKNOWLEDGE'),
              icon: const Icon(Icons.done_all_rounded, size: 18),
              label: const Text('Dismiss'),
            ),
          ),
        ],
      );
    }

    if (card.cardType == 'COMPLIANCE_EXPIRY') {
      return Row(
        children: [
          Expanded(
            child: OutlinedButton.icon(
              key: Key('compliance_snooze_btn_${card.id}'),
              style: OutlinedButton.styleFrom(
                padding: const EdgeInsets.symmetric(vertical: 10),
              ),
              onPressed: busy ? null : () => _handleComplianceSnooze(card),
              icon: const Icon(Icons.snooze_rounded, size: 18),
              label: const Text('Snooze 3d'),
            ),
          ),
          const SizedBox(width: 10),
          Expanded(
            child: ElevatedButton.icon(
              key: Key('compliance_renew_btn_${card.id}'),
              style: ElevatedButton.styleFrom(
                backgroundColor: AppColors.primary,
                foregroundColor: Colors.white,
                padding: const EdgeInsets.symmetric(vertical: 10),
              ),
              onPressed: busy ? null : () => _showComplianceRenewSheet(card),
              icon: const Icon(Icons.verified_outlined, size: 18),
              label: const Text('Renew'),
            ),
          ),
        ],
      );
    }

    // SETTLEMENT_READY
    return SizedBox(
      width: double.infinity,
      child: ElevatedButton.icon(
        style: ElevatedButton.styleFrom(
          backgroundColor: AppColors.statusGreen,
          foregroundColor: Colors.white,
          padding: const EdgeInsets.symmetric(vertical: 11),
        ),
        onPressed: busy
            ? null
            : () => _handleAction(card, 'APPROVE', sendWhatsAppAfter: true),
        icon: const Icon(Icons.send_rounded, size: 18),
        label: const Text('Approve & Send WhatsApp Slip'),
      ),
    );
  }

  Widget _buildActiveTripsStrip(
    BuildContext context,
    List<ActiveTripPreview> trips,
    bool isDark,
  ) {
    if (trips.isEmpty) {
      return VahanCard(
        padding: const EdgeInsets.all(16),
        child: Row(
          children: [
            const Icon(Icons.route_rounded, color: AppColors.coolGray),
            const SizedBox(width: 10),
            Expanded(
              child: Text(
                'No trips currently in transit.',
                style: Theme.of(context).textTheme.bodySmall,
              ),
            ),
            TextButton(
              onPressed: () => context.push('/trips/create'),
              child: const Text('+ Schedule'),
            ),
          ],
        ),
      );
    }

    return VahanCard(
      padding: const EdgeInsets.symmetric(vertical: 6),
      child: Column(
        children: [
          for (int i = 0; i < trips.length; i++) ...[
            if (i > 0)
              Divider(
                height: 1,
                color: isDark ? AppColors.darkBorder : AppColors.lightBorder,
              ),
            _ActiveTripRow(
              trip: trips[i],
              onTap: () => _openTripDetail(trips[i]),
            ),
          ],
        ],
      ),
    );
  }
}

class _PulseCounterTile extends StatelessWidget {
  final String label;
  final String value;
  final Color valueColor;

  const _PulseCounterTile({
    required this.label,
    required this.value,
    required this.valueColor,
  });

  @override
  Widget build(BuildContext context) {
    return VahanCard(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 12),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            value,
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
            style: TextStyle(
              color: valueColor,
              fontWeight: FontWeight.w800,
              fontSize: 18,
            ),
          ),
          const SizedBox(height: 3),
          Text(
            label,
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
            style: Theme.of(context).textTheme.bodySmall?.copyWith(
                  fontSize: 11,
                  fontWeight: FontWeight.w600,
                ),
          ),
        ],
      ),
    );
  }
}

class _ActiveTripRow extends StatelessWidget {
  final ActiveTripPreview trip;
  final VoidCallback onTap;

  const _ActiveTripRow({
    required this.trip,
    required this.onTap,
  });

  Color _pillColor(String pill) {
    switch (pill) {
      case 'GPS Offline':
        return AppColors.statusRed;
      case 'Stopped':
      case 'Bill Pending':
        return AppColors.statusAmber;
      case 'On Time':
      default:
        return AppColors.statusGreen;
    }
  }

  @override
  Widget build(BuildContext context) {
    return InkWell(
      onTap: onTap,
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
        child: Row(
          children: [
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    trip.vehicleNumber,
                    style: const TextStyle(
                      fontWeight: FontWeight.w800,
                      fontSize: 13,
                      color: AppColors.primary,
                    ),
                  ),
                  const SizedBox(height: 2),
                  Text(
                    trip.routeLabel,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(
                      fontWeight: FontWeight.w600,
                      fontSize: 14,
                    ),
                  ),
                ],
              ),
            ),
            const SizedBox(width: 8),
            VahanStatusBadge(
              label: trip.statusPill,
              color: _pillColor(trip.statusPill),
            ),
            const SizedBox(width: 4),
            const Icon(
              Icons.chevron_right_rounded,
              size: 18,
              color: AppColors.coolGray,
            ),
          ],
        ),
      ),
    );
  }
}

class _MorningBriefingSheet extends ConsumerStatefulWidget {
  final String previewText;
  final bool hasAudio;
  final ValueListenable<BriefingAudioStatus> audioStatusListenable;
  final VoidCallback onToggleAudio;
  final VoidCallback onAskVahan;

  const _MorningBriefingSheet({
    required this.previewText,
    required this.hasAudio,
    required this.audioStatusListenable,
    required this.onToggleAudio,
    required this.onAskVahan,
  });

  @override
  ConsumerState<_MorningBriefingSheet> createState() =>
      _MorningBriefingSheetState();
}

class _MorningBriefingSheetState extends ConsumerState<_MorningBriefingSheet> {
  @override
  void initState() {
    super.initState();
    Future.microtask(() {
      if (mounted) {
        ref.read(morningBriefingProvider.notifier).loadBriefing();
      }
    });
  }

  @override
  Widget build(BuildContext context) {
    final briefing = ref.watch(morningBriefingProvider);
    final syncedScript = briefing.todayScript?.trim();
    final headline = (syncedScript != null && syncedScript.isNotEmpty)
        ? syncedScript
        : (briefing.headline ?? widget.previewText);
    final items = briefing.items;
    final screenHeight = MediaQuery.sizeOf(context).height;
    final maxSheetHeight = screenHeight * 0.85;
    final maxHeadlineHeight = (screenHeight * 0.22).clamp(80.0, 180.0);
    final maxAlertsHeight = (screenHeight * 0.35).clamp(160.0, 320.0);

    return SafeArea(
      child: ConstrainedBox(
        constraints: BoxConstraints(maxHeight: maxSheetHeight),
        child: Padding(
          padding: const EdgeInsets.all(20),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  const Icon(Icons.auto_awesome, color: AppColors.primary),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text(
                      'Vahan Morning Brief',
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: Theme.of(context).textTheme.titleMedium?.copyWith(
                            fontWeight: FontWeight.w800,
                          ),
                    ),
                  ),
                  if (widget.hasAudio || briefing.isAudioLoading)
                    ValueListenableBuilder<BriefingAudioStatus>(
                      valueListenable: widget.audioStatusListenable,
                      builder: (context, audioStatus, _) {
                        final isAudioLoading =
                            audioStatus == BriefingAudioStatus.loading ||
                                briefing.isAudioLoading;
                        final isPlaying =
                            audioStatus == BriefingAudioStatus.playing;
                        return IconButton(
                          key: const Key('briefing_sheet_audio_button'),
                          tooltip: isAudioLoading
                              ? 'Loading morning audio'
                              : (isPlaying
                                  ? 'Pause morning audio'
                                  : 'Play morning audio'),
                          onPressed:
                              isAudioLoading ? null : widget.onToggleAudio,
                          icon: isAudioLoading
                              ? const SizedBox(
                                  width: 18,
                                  height: 18,
                                  child: CircularProgressIndicator(
                                    strokeWidth: 2,
                                  ),
                                )
                              : Icon(
                                  isPlaying
                                      ? Icons.pause_circle_filled_rounded
                                      : Icons.play_circle_filled_rounded,
                                  color: AppColors.primary,
                                ),
                        );
                      },
                    ),
                ],
              ),
              const SizedBox(height: 10),
              ConstrainedBox(
                constraints: BoxConstraints(maxHeight: maxHeadlineHeight),
                child: SingleChildScrollView(
                  child: Text(
                    headline,
                    style: const TextStyle(
                      fontWeight: FontWeight.w600,
                      fontSize: 14,
                    ),
                  ),
                ),
              ),
              if (briefing.isBriefingLoading && !briefing.hasLoaded)
                const Padding(
                  padding: EdgeInsets.symmetric(vertical: 16),
                  child: LinearProgressIndicator(
                    key: Key('briefing_content_loading_indicator'),
                  ),
                )
              else if (items.isNotEmpty) ...[
                const SizedBox(height: 12),
                Flexible(
                  fit: FlexFit.loose,
                  child: ConstrainedBox(
                    constraints: BoxConstraints(maxHeight: maxAlertsHeight),
                    child: SingleChildScrollView(
                      key: const Key('briefing_alerts_scroll_view'),
                      child: Column(
                        mainAxisSize: MainAxisSize.min,
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          for (int i = 0; i < items.length; i++) ...[
                            if (i > 0) const SizedBox(height: 8),
                            VahanCard(
                              padding: const EdgeInsets.all(10),
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Text(
                                    items[i].title,
                                    style: const TextStyle(
                                      fontWeight: FontWeight.w700,
                                      fontSize: 13,
                                    ),
                                  ),
                                  const SizedBox(height: 2),
                                  Text(
                                    items[i].summary,
                                    style: Theme.of(context).textTheme.bodySmall,
                                  ),
                                ],
                              ),
                            ),
                          ],
                        ],
                      ),
                    ),
                  ),
                ),
              ],
              const SizedBox(height: 12),
              SizedBox(
                width: double.infinity,
                child: ElevatedButton.icon(
                  key: const Key('briefing_open_copilot_button'),
                  style: ElevatedButton.styleFrom(
                    backgroundColor: AppColors.primary,
                    foregroundColor: Colors.white,
                    padding: const EdgeInsets.symmetric(
                      horizontal: 16,
                      vertical: 14,
                    ),
                  ),
                  onPressed: widget.onAskVahan,
                  icon: const Icon(Icons.mic_rounded),
                  label: const Text(
                    'Open Vahan Copilot',
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _ComplianceRenewSheet extends ConsumerStatefulWidget {
  final TodayActionCard card;

  const _ComplianceRenewSheet({required this.card});

  @override
  ConsumerState<_ComplianceRenewSheet> createState() =>
      _ComplianceRenewSheetState();
}

class _ComplianceRenewSheetState extends ConsumerState<_ComplianceRenewSheet> {
  final _formKey = GlobalKey<FormState>();
  late final TextEditingController _dateController;
  String? _stagedUploadId;
  bool _isUploading = false;
  bool _isSaving = false;

  @override
  void initState() {
    super.initState();
    final nextYear = DateTime.now().add(const Duration(days: 365));
    final defaultDate =
        '${nextYear.year}-${nextYear.month.toString().padLeft(2, '0')}-${nextYear.day.toString().padLeft(2, '0')}';
    _dateController = TextEditingController(text: defaultDate);
  }

  @override
  void dispose() {
    _dateController.dispose();
    super.dispose();
  }

  Future<void> _pickDate() async {
    final initial = DateTime.tryParse(_dateController.text.trim()) ??
        DateTime.now().add(const Duration(days: 365));
    final picked = await showDatePicker(
      context: context,
      initialDate: initial,
      firstDate: DateTime(2020),
      lastDate: DateTime(2045),
    );
    if (picked != null) {
      _dateController.text =
          '${picked.year}-${picked.month.toString().padLeft(2, '0')}-${picked.day.toString().padLeft(2, '0')}';
    }
  }

  Future<void> _uploadDocument(ImageSource source) async {
    final picker = ImagePicker();
    final picked = await picker.pickImage(source: source, imageQuality: 85);
    if (picked == null) return;

    setState(() => _isUploading = true);
    try {
      final docType = (widget.card.docType ?? 'COMPLIANCE').toUpperCase();
      final res = await ref.read(todayRepositoryProvider).stageComplianceDocument(
            filePath: picked.path,
            docCategory: docType,
          );
      if (!mounted) return;
      setState(() => _stagedUploadId = res['upload_id']?.toString());
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Document staged — will auto-save with renewal'),
        ),
      );
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text('Document upload failed: $e'),
            backgroundColor: AppColors.statusRed,
          ),
        );
      }
    } finally {
      if (mounted) setState(() => _isUploading = false);
    }
  }

  Future<void> _saveRenewal() async {
    if (!(_formKey.currentState?.validate() ?? false) || _isSaving) return;
    final vehicleId = widget.card.vehicleId;
    final docType = widget.card.docType;
    if (vehicleId == null || docType == null || docType.isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Missing vehicle compliance metadata.'),
          backgroundColor: AppColors.statusRed,
        ),
      );
      return;
    }

    setState(() => _isSaving = true);
    final err = await ref.read(todayFeedProvider.notifier).renewCompliance(
          card: widget.card,
          vehicleId: vehicleId,
          docType: docType,
          newExpiryDate: _dateController.text.trim(),
          stagedUploadId: _stagedUploadId,
        );
    if (!mounted) return;
    setState(() => _isSaving = false);

    if (err != null) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text('Renewal failed: $err'),
          backgroundColor: AppColors.statusRed,
        ),
      );
      return;
    }

    Navigator.of(context).pop();
    ScaffoldMessenger.of(context).showSnackBar(
      const SnackBar(content: Text('Compliance renewed & alert resolved')),
    );
  }

  @override
  Widget build(BuildContext context) {
    final bottomInset = MediaQuery.viewInsetsOf(context).bottom;
    return SafeArea(
      child: Padding(
        padding: EdgeInsets.fromLTRB(20, 20, 20, 20 + bottomInset),
        child: Form(
          key: _formKey,
          child: Column(
            key: const Key('compliance_renew_sheet'),
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  const Icon(Icons.verified_user_outlined, color: AppColors.primary),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text(
                      widget.card.title,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: Theme.of(context).textTheme.titleMedium?.copyWith(
                            fontWeight: FontWeight.w800,
                          ),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 6),
              Text(
                widget.card.explanation,
                style: Theme.of(context).textTheme.bodySmall,
              ),
              const SizedBox(height: 16),
              TextFormField(
                key: const Key('compliance_renew_date_field'),
                controller: _dateController,
                readOnly: true,
                onTap: _pickDate,
                decoration: InputDecoration(
                  labelText: 'New Expiry Date (YYYY-MM-DD)',
                  suffixIcon: IconButton(
                    icon: const Icon(Icons.calendar_today_rounded),
                    onPressed: _pickDate,
                  ),
                ),
                validator: (v) {
                  final raw = (v ?? '').trim();
                  if (raw.isEmpty || DateTime.tryParse(raw) == null) {
                    return 'Select a valid YYYY-MM-DD expiry date';
                  }
                  return null;
                },
              ),
              const SizedBox(height: 14),
              const Text(
                'Upload New Document (Optional)',
                style: TextStyle(fontWeight: FontWeight.w700, fontSize: 13),
              ),
              const SizedBox(height: 8),
              Row(
                children: [
                  Expanded(
                    child: OutlinedButton.icon(
                      key: const Key('compliance_upload_camera_btn'),
                      onPressed: _isUploading
                          ? null
                          : () => _uploadDocument(ImageSource.camera),
                      icon: const Icon(Icons.camera_alt_outlined, size: 18),
                      label: const Text('Camera'),
                    ),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: OutlinedButton.icon(
                      key: const Key('compliance_upload_gallery_btn'),
                      onPressed: _isUploading
                          ? null
                          : () => _uploadDocument(ImageSource.gallery),
                      icon: const Icon(Icons.photo_library_outlined, size: 18),
                      label: const Text('Gallery'),
                    ),
                  ),
                ],
              ),
              if (_isUploading) ...[
                const SizedBox(height: 8),
                const LinearProgressIndicator(),
              ],
              if (_stagedUploadId != null && _stagedUploadId!.isNotEmpty) ...[
                const SizedBox(height: 8),
                Row(
                  children: const [
                    Icon(Icons.check_circle_rounded,
                        size: 16, color: AppColors.statusGreen),
                    SizedBox(width: 6),
                    Expanded(
                      child: Text(
                        'Document attached — auto-saves on renewal',
                        style: TextStyle(
                          fontSize: 12,
                          fontWeight: FontWeight.w600,
                          color: AppColors.statusGreen,
                        ),
                      ),
                    ),
                  ],
                ),
              ],
              const SizedBox(height: 18),
              SizedBox(
                width: double.infinity,
                child: ElevatedButton.icon(
                  key: const Key('compliance_save_renewal_btn'),
                  style: ElevatedButton.styleFrom(
                    backgroundColor: AppColors.primary,
                    foregroundColor: Colors.white,
                    padding: const EdgeInsets.symmetric(vertical: 14),
                  ),
                  onPressed: (_isSaving || _isUploading) ? null : _saveRenewal,
                  icon: const Icon(Icons.check_rounded),
                  label: Text(
                    _isSaving ? 'Saving Renewal...' : 'Save Renewal',
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
