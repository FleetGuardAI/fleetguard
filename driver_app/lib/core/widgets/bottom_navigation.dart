import 'package:flutter/material.dart';
import '../config/theme/app_colors.dart';

/// Bottom navigation bar matching THE VAHAN white & deep green design system.
class VahanBottomNavigation extends StatelessWidget {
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
  Widget build(BuildContext context) {
    return Container(
      decoration: BoxDecoration(
        color: Colors.white,
        border: Border(top: BorderSide(color: AppColors.lightBorder)),
        boxShadow: [
          BoxShadow(
            color: AppColors.primaryDark.withValues(alpha: 0.05),
            blurRadius: 16,
            offset: const Offset(0, -4),
          ),
        ],
      ),
      child: NavigationBar(
        selectedIndex: selectedIndex,
        onDestinationSelected: onDestinationSelected,
        backgroundColor: Colors.white,
        surfaceTintColor: Colors.white,
        indicatorColor: AppColors.mutedGreen,
        destinations: [
          const NavigationDestination(
            icon: Icon(Icons.dashboard_outlined),
            selectedIcon: Icon(Icons.dashboard_rounded),
            label: 'Home',
          ),
          NavigationDestination(
            icon: Badge(
              isLabelVisible: unreadTrips > 0,
              label: Text('$unreadTrips'),
              child: const Icon(Icons.route_outlined),
            ),
            selectedIcon: Badge(
              isLabelVisible: unreadTrips > 0,
              label: Text('$unreadTrips'),
              child: const Icon(Icons.route_rounded),
            ),
            label: 'Trips',
          ),
          const NavigationDestination(
            icon: Icon(Icons.receipt_long_outlined),
            selectedIcon: Icon(Icons.receipt_long_rounded),
            label: 'Expenses',
          ),
          const NavigationDestination(
            icon: Icon(Icons.account_balance_wallet_outlined),
            selectedIcon: Icon(Icons.account_balance_wallet_rounded),
            label: 'Wallet',
          ),
        ],
      ),
    );
  }
}
