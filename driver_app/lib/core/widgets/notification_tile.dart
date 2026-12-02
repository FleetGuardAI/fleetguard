import 'package:flutter/material.dart';
import '../config/theme/app_colors.dart';

class NotificationTile extends StatelessWidget {
  const NotificationTile({
    super.key,
    required this.title,
    required this.body,
    required this.timestampLabel,
    required this.isRead,
    this.category = 'GENERAL',
    this.onTap,
  });

  final String title;
  final String body;
  final String timestampLabel;
  final bool isRead;
  final String category;
  final VoidCallback? onTap;

  IconData _iconForCategory(String cat) {
    switch (cat.toUpperCase()) {
      case 'TRIP':
        return Icons.route_rounded;
      case 'DOCUMENT':
        return Icons.folder_outlined;
      case 'MAINTENANCE':
        return Icons.build_circle_outlined;
      case 'PAYMENT':
      case 'WALLET':
      case 'EXPENSE':
        return Icons.account_balance_wallet_outlined;
      case 'EMERGENCY':
      case 'SOS':
        return Icons.warning_amber_rounded;
      default:
        return Icons.notifications_active_outlined;
    }
  }

  @override
  Widget build(BuildContext context) {
    return InkWell(
      onTap: onTap,
      borderRadius: BorderRadius.circular(16),
      child: Container(
        margin: const EdgeInsets.only(bottom: 10),
        padding: const EdgeInsets.all(14),
        decoration: BoxDecoration(
          color: isRead ? Colors.white : AppColors.mutedGreen.withValues(alpha: 0.45),
          borderRadius: BorderRadius.circular(16),
          border: Border.all(
            color: isRead ? AppColors.lightBorder : AppColors.mintBorder,
          ),
        ),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Container(
              padding: const EdgeInsets.all(10),
              decoration: BoxDecoration(
                color: isRead ? AppColors.lightInputFill : AppColors.primary.withValues(alpha: 0.14),
                borderRadius: BorderRadius.circular(12),
              ),
              child: Icon(
                _iconForCategory(category),
                color: isRead ? AppColors.slate : AppColors.primaryDark,
                size: 21,
              ),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Expanded(
                        child: Text(
                          title,
                          style: TextStyle(
                            fontSize: 14.5,
                            fontWeight: isRead ? FontWeight.w600 : FontWeight.w800,
                            color: AppColors.ink,
                          ),
                        ),
                      ),
                      if (!isRead)
                        Container(
                          width: 8,
                          height: 8,
                          decoration: const BoxDecoration(
                            color: AppColors.primary,
                            shape: BoxShape.circle,
                          ),
                        ),
                    ],
                  ),
                  const SizedBox(height: 4),
                  Text(
                    body,
                    style: const TextStyle(fontSize: 13, color: AppColors.slate, height: 1.35),
                  ),
                  const SizedBox(height: 6),
                  Text(
                    timestampLabel,
                    style: const TextStyle(fontSize: 11.5, color: AppColors.coolGray),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}
