import 'package:flutter/material.dart';
import '../config/theme/app_colors.dart';
import 'information_card.dart';
import 'status_badge.dart';

class VehicleCard extends StatelessWidget {
  const VehicleCard({
    super.key,
    required this.registrationNumber,
    this.makeModel,
    this.status,
    this.fuelType,
    this.odometerKm,
    this.onTap,
  });

  final String registrationNumber;
  final String? makeModel;
  final String? status;
  final String? fuelType;
  final double? odometerKm;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    return InformationCard(
      onTap: onTap,
      child: Row(
        children: [
          Container(
            padding: const EdgeInsets.all(12),
            decoration: BoxDecoration(
              gradient: AppColors.primaryGradient,
              borderRadius: BorderRadius.circular(14),
            ),
            child: const Icon(Icons.local_shipping_rounded, color: Colors.white, size: 26),
          ),
          const SizedBox(width: 14),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  registrationNumber,
                  style: const TextStyle(
                    fontSize: 16,
                    fontWeight: FontWeight.w800,
                    color: AppColors.ink,
                  ),
                ),
                if (makeModel != null && makeModel!.isNotEmpty) ...[
                  const SizedBox(height: 2),
                  Text(
                    makeModel!,
                    style: const TextStyle(fontSize: 13, color: AppColors.coolGray),
                  ),
                ],
                const SizedBox(height: 6),
                Wrap(
                  spacing: 8,
                  runSpacing: 4,
                  crossAxisAlignment: WrapCrossAlignment.center,
                  children: [
                    if (status != null) StatusBadge.fromStatus(status!, compact: true),
                    if (fuelType != null && fuelType!.isNotEmpty)
                      Text(
                        fuelType!,
                        style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: AppColors.primaryDark),
                      ),
                    if (odometerKm != null)
                      Text(
                        '${odometerKm!.toStringAsFixed(0)} km',
                        style: const TextStyle(fontSize: 12, color: AppColors.coolGray),
                      ),
                  ],
                ),
              ],
            ),
          ),
          if (onTap != null)
            const Icon(Icons.chevron_right_rounded, color: AppColors.coolGray),
        ],
      ),
    );
  }
}
