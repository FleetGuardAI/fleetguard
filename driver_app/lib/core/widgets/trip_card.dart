import 'package:flutter/material.dart';
import '../config/theme/app_colors.dart';
import 'information_card.dart';
import 'status_badge.dart';

class TripCard extends StatelessWidget {
  const TripCard({
    super.key,
    required this.tripCode,
    required this.origin,
    required this.destination,
    required this.status,
    this.distanceKm,
    this.scheduleText,
    this.customerName,
    this.onTap,
  });

  final String tripCode;
  final String origin;
  final String destination;
  final String status;
  final double? distanceKm;
  final String? scheduleText;
  final String? customerName;
  final VoidCallback? onTap;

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
                padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                decoration: BoxDecoration(
                  color: AppColors.mutedGreen,
                  borderRadius: BorderRadius.circular(8),
                ),
                child: Text(
                  tripCode,
                  style: const TextStyle(
                    fontWeight: FontWeight.w700,
                    fontSize: 12.5,
                    color: AppColors.primaryDark,
                  ),
                ),
              ),
              const Spacer(),
              StatusBadge.fromStatus(status, compact: true),
            ],
          ),
          const SizedBox(height: 12),
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Column(
                children: [
                  const Icon(Icons.radio_button_checked, size: 15, color: AppColors.primary),
                  Container(width: 2, height: 22, color: AppColors.mintBorder),
                  const Icon(Icons.location_on_rounded, size: 16, color: AppColors.error),
                ],
              ),
              const SizedBox(width: 10),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      origin,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 14, color: AppColors.ink),
                    ),
                    const SizedBox(height: 16),
                    Text(
                      destination,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 14, color: AppColors.ink),
                    ),
                  ],
                ),
              ),
            ],
          ),
          const SizedBox(height: 12),
          Divider(height: 1, color: AppColors.lightBorder),
          const SizedBox(height: 10),
          Row(
            children: [
              if (distanceKm != null) ...[
                const Icon(Icons.straighten_rounded, size: 15, color: AppColors.coolGray),
                const SizedBox(width: 4),
                Text(
                  '${distanceKm!.toStringAsFixed(1)} km',
                  style: const TextStyle(fontSize: 12.5, fontWeight: FontWeight.w600, color: AppColors.slate),
                ),
                const SizedBox(width: 14),
              ],
              if (scheduleText != null && scheduleText!.isNotEmpty) ...[
                const Icon(Icons.schedule_rounded, size: 15, color: AppColors.coolGray),
                const SizedBox(width: 4),
                Expanded(
                  child: Text(
                    scheduleText!,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(fontSize: 12, color: AppColors.coolGray),
                  ),
                ),
              ] else
                const Spacer(),
              const Text(
                'View Details',
                style: TextStyle(fontSize: 12.5, fontWeight: FontWeight.w700, color: AppColors.primaryDark),
              ),
              const Icon(Icons.chevron_right_rounded, size: 18, color: AppColors.primaryDark),
            ],
          ),
        ],
      ),
    );
  }
}
