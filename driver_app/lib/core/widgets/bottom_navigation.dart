import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../l10n/driver_strings.dart';
import '../../theme/sc1_theme.dart';

/// SC1 Driver v2 bottom navigation bar — pure white surface, 1px top hairline,
/// 4 bilingual tabs matching the Anodized Graphite & Warm Paper mockup.
class VahanBottomNavigation extends ConsumerWidget {
  const VahanBottomNavigation({
    super.key,
    required this.selectedIndex,
    required this.onDestinationSelected,
    this.unreadTrips = 0,
  });

  final int selectedIndex;
  final ValueChanged<int> onDestinationSelected;
  final int unreadTrips;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final strings = ref.watch(driverStringsProvider);

    final items = [
      (
        icon: Icons.alt_route_rounded,
        activeIcon: Icons.alt_route_rounded,
        label: strings.navMyTrip,
        badge: unreadTrips,
      ),
      (
        icon: Icons.receipt_long_outlined,
        activeIcon: Icons.receipt_long_rounded,
        label: strings.navExpenses,
        badge: 0,
      ),
      (
        icon: Icons.local_shipping_outlined,
        activeIcon: Icons.local_shipping_rounded,
        label: strings.navMyTruck,
        badge: 0,
      ),
      (
        icon: Icons.support_outlined,
        activeIcon: Icons.support_rounded,
        label: strings.navHelp,
        badge: 0,
      ),
    ];

    return Container(
      decoration: const BoxDecoration(
        color: SC1Colors.cardSurface,
        border: Border(
          top: BorderSide(color: SC1Colors.navBorder, width: 1),
        ),
      ),
      child: SafeArea(
        top: false,
        child: SizedBox(
          height: 62,
          child: Row(
            children: List.generate(items.length, (index) {
              final item = items[index];
              final isSelected = selectedIndex == index;
              final color = isSelected
                  ? SC1Colors.textPrimary
                  : SC1Colors.textInactiveNav;

              Widget iconWidget = Icon(
                isSelected ? item.activeIcon : item.icon,
                size: 22,
                color: color,
              );

              if (item.badge > 0) {
                iconWidget = Badge(
                  backgroundColor: SC1Colors.graphite,
                  label: Text(
                    item.badge > 99 ? '99+' : '${item.badge}',
                    style: const TextStyle(fontSize: 9.5, color: Colors.white),
                  ),
                  child: iconWidget,
                );
              }

              return Expanded(
                child: Material(
                  color: Colors.transparent,
                  child: InkWell(
                    key: ValueKey('sc1_nav_tab_$index'),
                    onTap: () => onDestinationSelected(index),
                    child: Padding(
                      padding: const EdgeInsets.symmetric(horizontal: 2),
                      child: Column(
                        mainAxisAlignment: MainAxisAlignment.center,
                        children: [
                          iconWidget,
                          const SizedBox(height: 4),
                          Text(
                            item.label,
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            textAlign: TextAlign.center,
                            style: SC1Typography.ui(
                              fontSize: 11,
                              fontWeight: isSelected
                                  ? FontWeight.w700
                                  : FontWeight.w500,
                              color: color,
                              height: 1.15,
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),
                ),
              );
            }),
          ),
        ),
      ),
    );
  }
}
