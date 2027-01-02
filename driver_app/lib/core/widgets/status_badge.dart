import 'package:flutter/material.dart';
import '../config/theme/app_colors.dart';

class StatusBadge extends StatelessWidget {
  factory StatusBadge.fromStatus(String rawStatus, {bool compact = false}) {
    final upper = rawStatus.trim().toUpperCase();
    final pretty = upper.replaceAll('_', ' ');

    Color color = AppColors.info;
    Color bgColor = const Color(0xFFEEF2F7);
    Color borderColor = const Color(0xFFD5DFEC);
    IconData icon = Icons.info_outline;

    if ([
      'APPROVED',
      'ACTIVE',
      'VERIFIED',
      'VALID',
      'COMPLETED',
      'SETTLED',
      'PAID',
      'ON_DUTY',
      'RESOLVED',
      'CLOSED',
    ].contains(upper)) {
      color = AppColors.success;
      bgColor = AppColors.successBg;
      borderColor = const Color(0xFFCDE4D5);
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
      'MISSING',
      'UNVERIFIED',
      'OPEN',
      'IN_PROGRESS',
    ].contains(upper)) {
      color = upper == 'IN_PROGRESS' ? AppColors.info : AppColors.warning;
      bgColor = upper == 'IN_PROGRESS' ? const Color(0xFFEEF2F7) : AppColors.warningBg;
      borderColor = upper == 'IN_PROGRESS' ? const Color(0xFFD5DFEC) : AppColors.warningBorder;
      icon = upper == 'IN_PROGRESS' ? Icons.play_circle_outline_rounded : Icons.schedule_rounded;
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
      final isNeutral = upper == 'OFF_DUTY' || upper == 'INACTIVE';
      color = isNeutral ? AppColors.coolGray : AppColors.error;
      bgColor = isNeutral ? AppColors.mutedGreen : AppColors.errorBg;
      borderColor = isNeutral ? AppColors.mintBorder : const Color(0xFFEACFCF);
      icon = isNeutral ? Icons.pause_circle_outline_rounded : Icons.error_outline_rounded;
    } else if (['DRAFT', 'ASSIGNED', 'CREATED', 'ACCEPTED'].contains(upper)) {
      color = AppColors.primary;
      bgColor = AppColors.mutedGreen;
      borderColor = AppColors.mintBorder;
      icon = Icons.assignment_turned_in_outlined;
    }

    return StatusBadge(
      label: pretty,
      color: color,
      backgroundColor: bgColor,
      borderColor: borderColor,
      icon: icon,
      compact: compact,
    );
  }

  const StatusBadge({
    super.key,
    required this.label,
    required this.color,
    this.backgroundColor,
    this.borderColor,
    this.icon,
    this.compact = false,
  });

  final String label;
  final Color color;
  final Color? backgroundColor;
  final Color? borderColor;
  final IconData? icon;
  final bool compact;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: EdgeInsets.symmetric(horizontal: compact ? 8 : 10, vertical: compact ? 3 : 5),
      decoration: BoxDecoration(
        color: backgroundColor ?? color.withValues(alpha: 0.12),
        borderRadius: BorderRadius.circular(6),
        border: Border.all(color: borderColor ?? color.withValues(alpha: 0.35)),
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
