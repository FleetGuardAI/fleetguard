import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import '../../../../core/network/api_client.dart';
import '../../../../core/services/owner_realtime_service.dart';
import '../../../../core/storage/offline_cache_service.dart';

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
        extendBody: false,
        bottomNavigationBar: Container(
          decoration: const BoxDecoration(
            color: Colors.white,
            border: Border(
              top: BorderSide(color: Color(0xFFDCD8CE), width: 1),
            ),
          ),
          child: SafeArea(
            top: false,
            bottom: true,
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 6),
              child: Row(
                mainAxisAlignment: MainAxisAlignment.spaceAround,
                children: [
                  _buildNavItem(context, Icons.today_rounded, 'Today', 0,
                      currentIndex, isDark),
                  _buildNavItem(context, Icons.route_rounded, 'Trips', 1,
                      currentIndex, isDark),
                  if (!hideVahanFab)
                    Semantics(
                      label: 'Ask Vahan',
                      button: true,
                      child: InkWell(
                        key: const Key('docked_ask_vahan_button'),
                        onTap: () => context.push('/copilot'),
                        borderRadius: BorderRadius.circular(24),
                        child: Container(
                          width: 44,
                          height: 44,
                          decoration: BoxDecoration(
                            color: const Color(0xFF1C1F22),
                            shape: BoxShape.circle,
                            boxShadow: [
                              BoxShadow(
                                color: Colors.black.withValues(alpha: 0.14),
                                blurRadius: 8,
                                offset: const Offset(0, 2),
                              ),
                            ],
                          ),
                          child: const Icon(
                            Icons.mic_rounded,
                            color: Colors.white,
                            size: 21,
                          ),
                        ),
                      ),
                    ),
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
    final activeColor = const Color(0xFF1C1F22);
    final inactiveColor = const Color(0xFF71717A);

    return Semantics(
      label: label,
      selected: isSelected,
      child: InkWell(
        onTap: () => _onItemTapped(index, context),
        borderRadius: BorderRadius.circular(10),
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 4),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Icon(
                icon,
                size: 21,
                color: isSelected ? activeColor : inactiveColor,
              ),
              const SizedBox(height: 3),
              Text(
                label,
                style: TextStyle(
                  color: isSelected ? activeColor : inactiveColor,
                  fontWeight: isSelected ? FontWeight.w700 : FontWeight.w500,
                  fontSize: 11,
                ),
              ),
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
