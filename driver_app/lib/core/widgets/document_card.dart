import 'package:flutter/material.dart';
import '../config/theme/app_colors.dart';
import 'information_card.dart';
import 'status_badge.dart';

class DocumentCard extends StatelessWidget {
  const DocumentCard({
    super.key,
    required this.title,
    required this.status,
    this.documentNumber,
    this.expiryDate,
    this.expiryStatus,
    this.rejectionReason,
    this.hasPreview = false,
    this.onPreviewTap,
    this.onUploadTap,
  });

  final String title;
  final String status;
  final String? documentNumber;
  final String? expiryDate;
  final String? expiryStatus;
  final String? rejectionReason;
  final bool hasPreview;
  final VoidCallback? onPreviewTap;
  final VoidCallback? onUploadTap;

  @override
  Widget build(BuildContext context) {
    return InformationCard(
      margin: const EdgeInsets.only(bottom: 12),
      borderColor: expiryStatus == 'EXPIRED'
          ? AppColors.error.withValues(alpha: 0.4)
          : expiryStatus == 'EXPIRING_SOON'
              ? AppColors.warning.withValues(alpha: 0.5)
              : null,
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
                child: const Icon(Icons.description_outlined, color: AppColors.primaryDark, size: 22),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      title,
                      style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 15, color: AppColors.ink),
                    ),
                    if (documentNumber != null && documentNumber!.isNotEmpty)
                      Text(
                        'No: $documentNumber',
                        style: const TextStyle(fontSize: 12.5, color: AppColors.coolGray),
                      ),
                  ],
                ),
              ),
              StatusBadge.fromStatus(status, compact: true),
            ],
          ),
          if (expiryDate != null && expiryDate!.isNotEmpty) ...[
            const SizedBox(height: 10),
            Row(
              children: [
                const Icon(Icons.event_available_rounded, size: 15, color: AppColors.slate),
                const SizedBox(width: 6),
                Text(
                  'Valid until: $expiryDate',
                  style: const TextStyle(fontSize: 12.5, fontWeight: FontWeight.w600, color: AppColors.slate),
                ),
                if (expiryStatus != null && expiryStatus!.isNotEmpty && expiryStatus != 'VALID') ...[
                  const SizedBox(width: 8),
                  StatusBadge.fromStatus(expiryStatus!, compact: true),
                ],
              ],
            ),
          ],
          if (rejectionReason != null && rejectionReason!.isNotEmpty) ...[
            const SizedBox(height: 8),
            Text(
              'Note: $rejectionReason',
              style: const TextStyle(fontSize: 12.5, color: AppColors.error, fontWeight: FontWeight.w500),
            ),
          ],
          const SizedBox(height: 10),
          Row(
            mainAxisAlignment: MainAxisAlignment.end,
            children: [
              if (hasPreview && onPreviewTap != null)
                TextButton.icon(
                  onPressed: onPreviewTap,
                  icon: const Icon(Icons.visibility_outlined, size: 18),
                  label: const Text('Preview'),
                ),
              if (onUploadTap != null)
                TextButton.icon(
                  onPressed: onUploadTap,
                  icon: const Icon(Icons.upload_file_rounded, size: 18),
                  label: Text(status == 'MISSING' || status == 'NONE' ? 'Upload' : 'Update'),
                ),
            ],
          ),
        ],
      ),
    );
  }
}
