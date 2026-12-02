import 'package:flutter/material.dart';
import '../config/theme/app_colors.dart';
import 'information_card.dart';
import 'status_badge.dart';

class ExpenseCard extends StatelessWidget {
  const ExpenseCard({
    super.key,
    required this.category,
    required this.amount,
    required this.status,
    required this.dateLabel,
    this.description,
    this.rejectionReason,
    this.hasReceipt = false,
    this.onTap,
    this.onActionTap,
    this.actionLabel,
  });

  final String category;
  final double amount;
  final String status;
  final String dateLabel;
  final String? description;
  final String? rejectionReason;
  final bool hasReceipt;
  final VoidCallback? onTap;
  final VoidCallback? onActionTap;
  final String? actionLabel;

  IconData _categoryIcon(String raw) {
    switch (raw.toUpperCase()) {
      case 'FUEL':
        return Icons.local_gas_station_rounded;
      case 'TOLL':
        return Icons.toll_rounded;
      case 'FOOD_ALLOWANCE':
      case 'FOOD':
        return Icons.restaurant_rounded;
      case 'MAINTENANCE':
        return Icons.build_rounded;
      case 'LODGING':
        return Icons.hotel_rounded;
      default:
        return Icons.receipt_long_rounded;
    }
  }

  @override
  Widget build(BuildContext context) {
    return InformationCard(
      margin: const EdgeInsets.only(bottom: 12),
      onTap: onTap,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Container(
                padding: const EdgeInsets.all(10),
                decoration: BoxDecoration(
                  color: AppColors.mutedGreen,
                  borderRadius: BorderRadius.circular(12),
                ),
                child: Icon(_categoryIcon(category), color: AppColors.primaryDark, size: 22),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      category.replaceAll('_', ' '),
                      style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 15, color: AppColors.ink),
                    ),
                    const SizedBox(height: 2),
                    Row(
                      children: [
                        Text(dateLabel, style: const TextStyle(fontSize: 12, color: AppColors.coolGray)),
                        if (hasReceipt) ...[
                          const SizedBox(width: 8),
                          const Icon(Icons.attachment_rounded, size: 14, color: AppColors.primary),
                        ],
                      ],
                    ),
                  ],
                ),
              ),
              Column(
                crossAxisAlignment: CrossAxisAlignment.end,
                children: [
                  Text(
                    '₹${amount.toStringAsFixed(0)}',
                    style: const TextStyle(
                      fontWeight: FontWeight.w800,
                      fontSize: 16,
                      color: AppColors.ink,
                    ),
                  ),
                  const SizedBox(height: 4),
                  StatusBadge.fromStatus(status, compact: true),
                ],
              ),
            ],
          ),
          if (description != null && description!.isNotEmpty) ...[
            const SizedBox(height: 8),
            Text(
              description!,
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
              style: const TextStyle(fontSize: 13, color: AppColors.slate),
            ),
          ],
          if (rejectionReason != null && rejectionReason!.isNotEmpty) ...[
            const SizedBox(height: 8),
            Container(
              width: double.infinity,
              padding: const EdgeInsets.all(10),
              decoration: BoxDecoration(
                color: AppColors.error.withValues(alpha: 0.08),
                borderRadius: BorderRadius.circular(10),
              ),
              child: Text(
                'Reason: $rejectionReason',
                style: const TextStyle(fontSize: 12.5, color: AppColors.error, fontWeight: FontWeight.w500),
              ),
            ),
          ],
          if (onActionTap != null && actionLabel != null) ...[
            const SizedBox(height: 8),
            Align(
              alignment: Alignment.centerRight,
              child: TextButton.icon(
                onPressed: onActionTap,
                icon: const Icon(Icons.edit_outlined, size: 17),
                label: Text(actionLabel!),
              ),
            ),
          ],
        ],
      ),
    );
  }
}
