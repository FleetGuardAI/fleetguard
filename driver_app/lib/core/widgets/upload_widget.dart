import 'package:flutter/material.dart';
import '../config/theme/app_colors.dart';

class UploadWidget extends StatelessWidget {
  const UploadWidget({
    super.key,
    required this.title,
    this.subtitle = 'Tap to take a photo or choose from gallery',
    this.isUploading = false,
    this.isCompleted = false,
    this.onTap,
    this.previewChild,
  });

  final String title;
  final String subtitle;
  final bool isUploading;
  final bool isCompleted;
  final VoidCallback? onTap;
  final Widget? previewChild;

  @override
  Widget build(BuildContext context) {
    return InkWell(
      onTap: isUploading ? null : onTap,
      borderRadius: BorderRadius.circular(16),
      child: Container(
        width: double.infinity,
        padding: const EdgeInsets.all(16),
        decoration: BoxDecoration(
          color: isCompleted ? AppColors.mutedGreen.withValues(alpha: 0.45) : Colors.white,
          borderRadius: BorderRadius.circular(16),
          border: Border.all(
            color: isCompleted ? AppColors.primary : AppColors.lightBorder,
            width: isCompleted ? 1.5 : 1,
          ),
        ),
        child: previewChild ??
            Row(
              children: [
                Container(
                  padding: const EdgeInsets.all(12),
                  decoration: BoxDecoration(
                    color: AppColors.mutedGreen,
                    borderRadius: BorderRadius.circular(12),
                  ),
                  child: isUploading
                      ? const SizedBox(
                          width: 22,
                          height: 22,
                          child: CircularProgressIndicator(strokeWidth: 2, color: AppColors.primary),
                        )
                      : Icon(
                          isCompleted ? Icons.check_circle_rounded : Icons.cloud_upload_outlined,
                          color: AppColors.primaryDark,
                          size: 24,
                        ),
                ),
                const SizedBox(width: 14),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        title,
                        style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 14.5, color: AppColors.ink),
                      ),
                      const SizedBox(height: 2),
                      Text(
                        isUploading ? 'Uploading file securely...' : subtitle,
                        style: const TextStyle(fontSize: 12.5, color: AppColors.coolGray),
                      ),
                    ],
                  ),
                ),
                const Icon(Icons.add_a_photo_outlined, color: AppColors.primaryDark, size: 20),
              ],
            ),
      ),
    );
  }
}
