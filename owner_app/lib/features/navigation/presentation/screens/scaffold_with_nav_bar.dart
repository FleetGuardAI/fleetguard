import 'dart:async';
import 'dart:ui';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:fleetguard_owner/l10n/app_localizations.dart';
import '../../../../core/theme/app_colors.dart';
import '../../../../core/services/owner_realtime_service.dart';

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
        final title = msg['title']?.toString() ?? 'Fleet Update';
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
    final loc = AppLocalizations.of(context)!;
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final currentIndex = _calculateSelectedIndex(context);
    final isOffline = ref.watch(ownerConnectionLostProvider);

    return Scaffold(
      body: Column(
        children: [
          if (isOffline)
            MaterialBanner(
              backgroundColor: Colors.orange.shade100,
              leading: const Icon(Icons.wifi_off, color: Colors.deepOrange),
              content: const Text(
                'Live fleet connection interrupted. Reconnecting...',
                style: TextStyle(color: Colors.deepOrange, fontSize: 12, fontWeight: FontWeight.w600),
              ),
              actions: [
                TextButton(
                  onPressed: () => ref.read(ownerRealtimeServiceProvider).start(),
                  child: const Text('Retry'),
                ),
              ],
            ),
          Expanded(child: widget.child),
        ],
      ),
      extendBody: true, // Allow body to flow behind the bottom nav bar
      bottomNavigationBar: SafeArea(
        bottom: true,
        child: Container(
          margin: const EdgeInsets.only(left: 16, right: 16, bottom: 16),
          decoration: BoxDecoration(
            color: isDark ? AppColors.darkCardBackground.withValues(alpha: 0.8) : AppColors.lightCardBackground.withValues(alpha: 0.9),
            borderRadius: BorderRadius.circular(32),
            border: Border.all(
              color: isDark ? Colors.white.withValues(alpha: 0.1) : Colors.black.withValues(alpha: 0.05),
              width: 1,
            ),
            boxShadow: [
              BoxShadow(
                color: Colors.black.withValues(alpha: 0.1),
                blurRadius: 20,
                offset: const Offset(0, 10),
              ),
            ],
          ),
          child: ClipRRect(
            borderRadius: BorderRadius.circular(32),
            child: BackdropFilter(
              filter: ImageFilter.blur(sigmaX: 10, sigmaY: 10),
              child: Padding(
                padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 8),
                child: Row(
                  mainAxisAlignment: MainAxisAlignment.spaceAround,
                  children: [
                    _buildNavItem(context, Icons.home, loc.home, 0, currentIndex, isDark),
                    _buildNavItem(context, Icons.local_shipping, loc.fleet, 1, currentIndex, isDark),
                    _buildNavItem(context, Icons.route, loc.trips, 2, currentIndex, isDark),
                    _buildNavItem(context, Icons.account_balance_wallet, loc.finance, 3, currentIndex, isDark),
                    _buildNavItem(context, Icons.auto_awesome, 'Copilot', 4, currentIndex, isDark),
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildNavItem(BuildContext context, IconData icon, String label, int index, int currentIndex, bool isDark) {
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
          padding: EdgeInsets.symmetric(horizontal: isSelected ? 16 : 12, vertical: 8),
          decoration: BoxDecoration(
            color: isSelected 
                ? (isDark ? AppColors.primary.withValues(alpha: 0.2) : AppColors.primary.withValues(alpha: 0.15))
                : Colors.transparent,
            borderRadius: BorderRadius.circular(24),
          ),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              Icon(
                icon,
                size: 24,
                color: isSelected 
                    ? AppColors.primary 
                    : (isDark ? AppColors.darkOnSurfaceVariant : AppColors.lightOnSurfaceVariant),
              ),
              if (isSelected) ...[
                const SizedBox(width: 6),
                Text(
                  label,
                  style: TextStyle(
                    color: isDark ? AppColors.darkOnSurface : AppColors.primary,
                    fontWeight: FontWeight.bold,
                    fontSize: 14,
                  ),
                ),
              ]
            ],
          ),
        ),
      ),
    );
  }

  static int _calculateSelectedIndex(BuildContext context) {
    final String location = GoRouterState.of(context).uri.toString();
    if (location.startsWith('/dashboard')) return 0;
    if (location.startsWith('/fleet')) return 1;
    if (location.startsWith('/trips')) return 2;
    if (location.startsWith('/finance')) return 3;
    if (location.startsWith('/copilot')) return 4;
    return 0;
  }

  void _onItemTapped(int index, BuildContext context) {
    switch (index) {
      case 0:
        context.go('/dashboard');
        break;
      case 1:
        context.go('/fleet');
        break;
      case 2:
        context.go('/trips');
        break;
      case 3:
        context.go('/finance');
        break;
      case 4:
        context.go('/copilot');
        break;
    }
  }
}
