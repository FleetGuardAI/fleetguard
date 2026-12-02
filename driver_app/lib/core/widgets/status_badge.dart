import 'package:flutter/material.dart';
import '../config/theme/app_colors.dart';

class StatusBadge extends StatelessWidget {
  const StatusBadge({
    super.key,
    required this.label,
    required this.color,
    this.icon,
    this.compact = false,
  });

  final String label;
  final Color color;
  final IconData? icon;
  final bool compact;

  factory StatusBadge.fromStatus(String rawStatus, {bool compact = false}) {
    final upper = rawStatus.trim().toUpperCase();
    final pretty = upper.replaceAll('_', ' ');

    Color color = AppColors.info;
    IconData icon = Icons.info_outline;

    if ([
      'APPROVED',
      'ACTIVE',
      'VERIFIED',
      'COMPLETED',
      'SETTLED',
      'PAID',
      'ON_DUTY',
      'RESOLVED',
      'CLOSED',
    ].contains(upper)) {
      color = AppColors.success;
      icon = Icons.check_circle_outline_rounded;
    } else if ([
      'PENDING',
      'PENDING_APPROVAL',
      'PENDING_DOCUMENTS',
      'UNDER_REVIEW',
      'DELAYED',
      'PAUSED',
      'ON_HOLD',
      'ON_BREAK',
      'DISPUTED',
      'EXPIRING_SOON',
      'OPEN',
      'IN_PROGRESS',
    ].contains(upper)) {
      color = upper == 'IN_PROGRESS' ? AppColors.info : AppColors.warning;
      icon = upper == 'IN_PROGRESS'
          ? Icons.play_circle_outline_rounded
          : Icons.schedule_rounded;
    } else if ([
      'REJECTED',
      'SUSPENDED',
      'CANCELLED',
      'EXPIRED',
      'OFF_DUTY',
      'OBSTRUCTION_REPORTED',
      'INACTIVE',
      'CRITICAL',
    ].contains(upper)) {
      color = upper == 'OFF_DUTY' || upper == 'INACTIVE'
          ? AppColors.coolGray
          : AppColors.error;
      icon = upper == 'OFF_DUTY' || upper == 'INACTIVE'
          ? Icons.pause_circle_outline_rounded
          : Icons.error_outline_rounded;
    } else if (['DRAFT', 'ASSIGNED', 'CREATED', 'ACCEPTED'].contains(upper)) {
      color = AppColors.primary;
      icon = Icons.assignment_turned_in_outlined;
    }

    return StatusBadge(
      label: pretty,
      color: color,
      icon: icon,
      compact: compact,
    );
  }

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: EdgeInsets.symmetric(
        horizontal: compact ? 8 : 10,
        vertical: compact ? 3 : 5,
      ),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.12),
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: color.withValues(alpha: 0.35)),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          if (icon != null) ...[
            Icon(icon, size: compact ? 12 : 14, color: color),
            const SizedBox(width: 4),
          ],
          Text(
            label,
            style: TextStyle(
              color: color,
              fontSize: compact ? 10.5 : 11.5,
              fontWeight: FontWeight.w700,
              letterSpacing: 0.2,
            ),
          ),
        ],
      ),
    );
  }
}
