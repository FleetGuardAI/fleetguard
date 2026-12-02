import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';
import '../config/theme/app_colors.dart';
import 'status_badge.dart';

/// Slide-out navigation drawer giving quick access to every driver module.
class VahanNavigationDrawer extends StatelessWidget {
  const VahanNavigationDrawer({
    super.key,
    required this.driverName,
    required this.companyName,
    this.phoneNumber,
    this.verificationStatus,
    this.dutyStatus,
    required this.onLogout,
  });

  final String driverName;
  final String companyName;
  final String? phoneNumber;
  final String? verificationStatus;
  final String? dutyStatus;
  final VoidCallback onLogout;

  @override
  Widget build(BuildContext context) {
    final location = GoRouterState.of(context).matchedLocation;

    return Drawer(
      backgroundColor: Colors.white,
      child: Column(
        children: [
          Container(
            width: double.infinity,
            padding: const EdgeInsets.fromLTRB(20, 52, 20, 20),
            decoration: const BoxDecoration(
              gradient: AppColors.heroCardGradient,
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    CircleAvatar(
                      radius: 26,
                      backgroundColor: Colors.white.withValues(alpha: 0.2),
                      child: Text(
                        driverName.isNotEmpty ? driverName[0].toUpperCase() : 'D',
                        style: const TextStyle(
                          fontSize: 22,
                          fontWeight: FontWeight.w800,
                          color: Colors.white,
                        ),
                      ),
                    ),
                    const SizedBox(width: 14),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            driverName.isNotEmpty ? driverName : 'Driver Partner',
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: const TextStyle(
                              color: Colors.white,
                              fontSize: 17,
                              fontWeight: FontWeight.w700,
                            ),
                          ),
                          const SizedBox(height: 2),
                          Text(
                            companyName.isNotEmpty ? companyName : 'THE VAHAN Fleet',
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: TextStyle(
                              color: Colors.white.withValues(alpha: 0.85),
                              fontSize: 13,
                            ),
                          ),
                          if (phoneNumber != null && phoneNumber!.isNotEmpty)
                            Text(
                              phoneNumber!,
                              style: TextStyle(
                                color: Colors.white.withValues(alpha: 0.72),
                                fontSize: 12,
                              ),
                            ),
                        ],
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 14),
                Wrap(
                  spacing: 8,
                  runSpacing: 6,
                  children: [
                    if (verificationStatus != null)
                      StatusBadge.fromStatus(verificationStatus!, compact: true),
                    if (dutyStatus != null)
                      StatusBadge.fromStatus(dutyStatus!, compact: true),
                  ],
                ),
              ],
            ),
          ),
          Expanded(
            child: ListView(
              padding: const EdgeInsets.symmetric(vertical: 8),
              children: [
                _DrawerTile(
                  icon: Icons.dashboard_rounded,
                  label: 'Home Dashboard',
                  selected: location == '/dashboard',
                  onTap: () {
                    Navigator.pop(context);
                    context.go('/dashboard');
                  },
                ),
                _DrawerTile(
                  icon: Icons.route_rounded,
                  label: 'My Trips & History',
                  selected: location.startsWith('/trips'),
                  onTap: () {
                    Navigator.pop(context);
                    context.go('/trips');
                  },
                ),
                _DrawerTile(
                  icon: Icons.local_shipping_outlined,
                  label: 'Assigned Vehicle & Inspections',
                  selected: location == '/vehicle',
                  onTap: () {
                    Navigator.pop(context);
                    context.push('/vehicle');
                  },
                ),
                _DrawerTile(
                  icon: Icons.receipt_long_rounded,
                  label: 'Expenses & Reimbursements',
                  selected: location.startsWith('/expenses'),
                  onTap: () {
                    Navigator.pop(context);
                    context.go('/expenses');
                  },
                ),
                _DrawerTile(
                  icon: Icons.account_balance_wallet_rounded,
                  label: 'Wallet, Payouts & Advances',
                  selected: location.startsWith('/wallet'),
                  onTap: () {
                    Navigator.pop(context);
                    context.go('/wallet');
                  },
                ),
                _DrawerTile(
                  icon: Icons.folder_shared_outlined,
                  label: 'Documents & Expiry Tracker',
                  selected: location == '/documents',
                  onTap: () {
                    Navigator.pop(context);
                    context.push('/documents');
                  },
                ),
                _DrawerTile(
                  icon: Icons.support_agent_rounded,
                  label: 'Support Tickets & Helpdesk',
                  selected: location == '/support',
                  onTap: () {
                    Navigator.pop(context);
                    context.push('/support');
                  },
                ),
                _DrawerTile(
                  icon: Icons.emergency_share_outlined,
                  label: 'Emergency SOS & Breakdowns',
                  selected: location == '/emergency',
                  accentColor: AppColors.error,
                  onTap: () {
                    Navigator.pop(context);
                    context.push('/emergency');
                  },
                ),
                _DrawerTile(
                  icon: Icons.notifications_outlined,
                  label: 'Notifications',
                  selected: location == '/notifications',
                  onTap: () {
                    Navigator.pop(context);
                    context.push('/notifications');
                  },
                ),
                const Divider(height: 20),
                _DrawerTile(
                  icon: Icons.person_outline_rounded,
                  label: 'My Profile',
                  selected: location == '/profile',
                  onTap: () {
                    Navigator.pop(context);
                    context.push('/profile');
                  },
                ),
                _DrawerTile(
                  icon: Icons.qr_code_scanner_rounded,
                  label: 'Switch Fleet (Scan QR)',
                  onTap: () {
                    Navigator.pop(context);
                    context.push('/auth/qr-scan');
                  },
                ),
                _DrawerTile(
                  icon: Icons.settings_outlined,
                  label: 'App Settings',
                  selected: location == '/settings',
                  onTap: () {
                    Navigator.pop(context);
                    context.push('/settings');
                  },
                ),
              ],
            ),
          ),
          const Divider(height: 1),
          ListTile(
            leading: const Icon(Icons.logout_rounded, color: AppColors.error),
            title: const Text(
              'Sign Out',
              style: TextStyle(color: AppColors.error, fontWeight: FontWeight.w700),
            ),
            onTap: () {
              Navigator.pop(context);
              onLogout();
            },
          ),
          const SizedBox(height: 8),
        ],
      ),
    );
  }
}

class _DrawerTile extends StatelessWidget {
  const _DrawerTile({
    required this.icon,
    required this.label,
    required this.onTap,
    this.selected = false,
    this.accentColor,
  });

  final IconData icon;
  final String label;
  final VoidCallback onTap;
  final bool selected;
  final Color? accentColor;

  @override
  Widget build(BuildContext context) {
    final color = selected
        ? AppColors.primaryDark
        : (accentColor ?? AppColors.ink);
    return ListTile(
      selected: selected,
      selectedTileColor: AppColors.mutedGreen,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
      contentPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 2),
      leading: Icon(icon, color: color, size: 22),
      title: Text(
        label,
        style: TextStyle(
          color: color,
          fontSize: 14,
          fontWeight: selected ? FontWeight.w700 : FontWeight.w500,
        ),
      ),
      onTap: onTap,
    );
  }
}
