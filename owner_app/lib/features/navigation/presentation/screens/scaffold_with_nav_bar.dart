import 'dart:async';
import 'dart:ui';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import '../../../../core/network/api_client.dart';
import '../../../../core/services/owner_realtime_service.dart';
import '../../../../core/storage/offline_cache_service.dart';
import '../../../../core/theme/app_colors.dart';

final vahanFabHiddenProvider = StateProvider<bool>((ref) => false);

class ScaffoldWithNavBar extends ConsumerStatefulWidget {
  const ScaffoldWithNavBar({
    required this.child,
    super.key,
  });

  final Widget child;

  @override
  ConsumerState<ScaffoldWithNavBar> createState() => _ScaffoldWithNavBarState();
}

class _ScaffoldWithNavBarState extends ConsumerState<ScaffoldWithNavBar> {
  StreamSubscription<Map<String, dynamic>>? _eventSub;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      final svc = ref.read(ownerRealtimeServiceProvider);
      svc.start();
      _eventSub = svc.events.listen((msg) {
        if (!mounted) return;
        final type = (msg['event'] ?? msg['type'] ?? '').toString().toLowerCase();
        // Suppress high-frequency GPS coordinate spam from snackbars
        if (type == 'location_update' || type == 'pong') return;
        final title = msg['title']?.toString() ?? '';
        final body = (msg['message'] ?? msg['description'] ?? '').toString();
        if (title.isNotEmpty) {
          ScaffoldMessenger.of(context).showSnackBar(
            SnackBar(
              content: Text(body.isNotEmpty ? '$title: $body' : title),
              duration: const Duration(seconds: 3),
            ),
          );
        }
      });
    });
  }

  @override
  void dispose() {
    _eventSub?.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final currentIndex = _calculateSelectedIndex(context);
    final isSocketDown = ref.watch(ownerConnectionLostProvider);
    final isOffline = ref.watch(isOfflineModeProvider);
    final pendingSync = ref.watch(pendingSyncCountProvider);
    final hideVahanFab = ref.watch(vahanFabHiddenProvider);
    final showOfflineBanner = isOffline || pendingSync > 0;
    final showSocketBanner = !showOfflineBanner && isSocketDown;
    final hasTopBanner = showOfflineBanner || showSocketBanner;

    return PopScope(
      canPop: currentIndex == 0,
      onPopInvokedWithResult: (didPop, _) {
        if (!didPop && currentIndex != 0) {
          context.go('/today');
        }
      },
      child: Scaffold(
        body: Column(
          children: [
            if (showOfflineBanner)
              ColoredBox(
                color: Colors.amber.shade100,
                child: SafeArea(
                  bottom: false,
                  child: MaterialBanner(
                    backgroundColor: Colors.amber.shade100,
                    leading: const Icon(Icons.cloud_off_rounded, color: Colors.brown),
                    content: Text(
                      isOffline
                          ? 'Offline mode — showing last verified snapshot.${pendingSync > 0 ? ' $pendingSync queued action(s).' : ''}'
                          : '$pendingSync offline action(s) queued to sync.',
                      style: const TextStyle(
                          color: Colors.brown,
                          fontSize: 12,
                          fontWeight: FontWeight.w600),
                    ),
                    actions: [
                      TextButton(
                        onPressed: () async {
                          await ref.read(apiClientProvider).flushPendingActions();
                          final left = await ref
                              .read(offlineCacheServiceProvider)
                              .getPendingActions();
                          ref.read(pendingSyncCountProvider.notifier).state =
                              left.length;
                        },
                        child: const Text('Sync Now'),
                      ),
                    ],
                  ),
                ),
              )
            else if (showSocketBanner)
              ColoredBox(
                color: Colors.orange.shade100,
                child: SafeArea(
                  bottom: false,
                  child: MaterialBanner(
                    backgroundColor: Colors.orange.shade100,
                    leading: const Icon(Icons.wifi_off, color: Colors.deepOrange),
                    content: const Text(
                      'Live fleet connection interrupted. Reconnecting...',
                      style: TextStyle(
                          color: Colors.deepOrange,
                          fontSize: 12,
                          fontWeight: FontWeight.w600),
                    ),
                    actions: [
                      TextButton(
                        onPressed: () => ref
                            .read(ownerRealtimeServiceProvider)
                            .resetAndReconnect(),
                        child: const Text('Retry'),
                      ),
                    ],
                  ),
                ),
              ),
            Expanded(
              child: MediaQuery.removePadding(
                context: context,
                removeTop: hasTopBanner,
                child: widget.child,
              ),
            ),
          ],
        ),
        extendBody: true,
        floatingActionButton: hideVahanFab
            ? null
            : FloatingActionButton.extended(
                heroTag: 'vahan_copilot_fab',
                onPressed: () => context.push('/copilot'),
                backgroundColor: AppColors.primary,
                foregroundColor: Colors.white,
                icon: const Icon(Icons.mic_rounded),
                label: const Text(
                  'Vahan',
                  style: TextStyle(fontWeight: FontWeight.w700),
                ),
              ),
        bottomNavigationBar: SafeArea(
          bottom: true,
          child: Container(
            margin: const EdgeInsets.only(left: 12, right: 12, bottom: 12),
            decoration: BoxDecoration(
              color: isDark
                  ? AppColors.darkCardBackground.withValues(alpha: 0.9)
                  : AppColors.lightCardBackground.withValues(alpha: 0.94),
              borderRadius: BorderRadius.circular(28),
              border: Border.all(
                color: isDark
                    ? Colors.white.withValues(alpha: 0.1)
                    : AppColors.lightBorder,
                width: 1,
              ),
              boxShadow: [
                BoxShadow(
                  color: Colors.black.withValues(alpha: 0.08),
                  blurRadius: 18,
                  offset: const Offset(0, 8),
                ),
              ],
            ),
            child: ClipRRect(
              borderRadius: BorderRadius.circular(28),
              child: BackdropFilter(
                filter: ImageFilter.blur(sigmaX: 10, sigmaY: 10),
                child: Padding(
                  padding:
                      const EdgeInsets.symmetric(horizontal: 6, vertical: 8),
                  child: Row(
                    mainAxisAlignment: MainAxisAlignment.spaceAround,
                    children: [
                      _buildNavItem(context, Icons.today_rounded, 'Today', 0,
                          currentIndex, isDark),
                      _buildNavItem(context, Icons.route_rounded, 'Trips', 1,
                          currentIndex, isDark),
                      _buildNavItem(
                          context,
                          Icons.account_balance_wallet_rounded,
                          'Khata',
                          2,
                          currentIndex,
                          isDark),
                      _buildNavItem(context, Icons.local_shipping_rounded,
                          'Fleet', 3, currentIndex, isDark),
                    ],
                  ),
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildNavItem(
    BuildContext context,
    IconData icon,
    String label,
    int index,
    int currentIndex,
    bool isDark,
  ) {
    final isSelected = index == currentIndex;

    return Semantics(
      label: label,
      selected: isSelected,
      child: GestureDetector(
        onTap: () => _onItemTapped(index, context),
        behavior: HitTestBehavior.opaque,
        child: AnimatedContainer(
          duration: const Duration(milliseconds: 200),
          curve: Curves.easeOutCubic,
          padding:
              EdgeInsets.symmetric(horizontal: isSelected ? 14 : 10, vertical: 8),
          decoration: BoxDecoration(
            color: isSelected
                ? (isDark
                    ? AppColors.primary.withValues(alpha: 0.22)
                    : AppColors.primary.withValues(alpha: 0.14))
                : Colors.transparent,
            borderRadius: BorderRadius.circular(22),
          ),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              Icon(
                icon,
                size: 22,
                color: isSelected
                    ? AppColors.primary
                    : (isDark
                        ? AppColors.darkOnSurfaceVariant
                        : AppColors.lightOnSurfaceVariant),
              ),
              if (isSelected) ...[
                const SizedBox(width: 6),
                Text(
                  label,
                  style: TextStyle(
                    color: isDark ? AppColors.darkOnSurface : AppColors.primary,
                    fontWeight: FontWeight.bold,
                    fontSize: 13,
                  ),
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }

  static int _calculateSelectedIndex(BuildContext context) {
    final String location = GoRouterState.of(context).uri.toString();
    if (location.startsWith('/today')) return 0;
    if (location.startsWith('/trips')) return 1;
    if (location.startsWith('/khata') ||
        location.startsWith('/finance') ||
        location.startsWith('/payments')) {
      return 2;
    }
    if (location.startsWith('/fleet')) return 3;
    return 0;
  }

  void _onItemTapped(int index, BuildContext context) {
    switch (index) {
      case 0:
        context.go('/today');
        break;
      case 1:
        context.go('/trips');
        break;
      case 2:
        context.go('/khata');
        break;
      case 3:
        context.go('/fleet');
        break;
    }
  }
}
