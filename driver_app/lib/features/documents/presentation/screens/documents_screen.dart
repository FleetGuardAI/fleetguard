import 'dart:io';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:image_picker/image_picker.dart';
import 'package:url_launcher/url_launcher.dart';
import '../../../../core/config/theme/app_colors.dart';
import '../../../../core/widgets/vahan_widgets.dart';
import '../../../auth/data/auth_repository.dart';
import '../providers/documents_provider.dart';

class DocumentsScreen extends ConsumerStatefulWidget {
  const DocumentsScreen({super.key});

  @override
  ConsumerState<DocumentsScreen> createState() => _DocumentsScreenState();
}

class _DocumentsScreenState extends ConsumerState<DocumentsScreen> {
  final List<Map<String, String>> _requiredDocs = [
    {'type': 'license_front', 'title': 'Driving License (Front)'},
    {'type': 'license_back', 'title': 'Driving License (Back)'},
    {'type': 'aadhaar_front', 'title': 'Aadhaar Card (Front)'},
    {'type': 'aadhaar_back', 'title': 'Aadhaar Card (Back)'},
    {'type': 'pan_card', 'title': 'PAN Card'},
    {'type': 'selfie', 'title': 'Selfie'},
  ];

  Map<String, String> _uploadingStatus = {};

  Future<void> _uploadDoc(String type) async {
    final source = await VahanBottomSheet.show<ImageSource>(
      context,
      title: 'Upload Document',
      subtitle: 'Capture a photo or choose from gallery',
      child: Column(
        children: [
          ListTile(
            leading: const Icon(Icons.camera_alt_rounded, color: AppColors.primaryDark),
            title: const Text('Take Photo with Camera'),
            onTap: () => Navigator.pop(context, ImageSource.camera),
          ),
          ListTile(
            leading: const Icon(Icons.photo_library_rounded, color: AppColors.primaryDark),
            title: const Text('Select from Gallery'),
            onTap: () => Navigator.pop(context, ImageSource.gallery),
          ),
        ],
      ),
    );
    if (source == null || !mounted) return;

    final picker = ImagePicker();
    final file = await picker.pickImage(source: source, imageQuality: 78);
    if (file == null || !mounted) return;

    final allowNonExpiring = type.startsWith('aadhaar') || type == 'selfie' || type == 'pan_card';
    DateTime? selectedExpiry;
    bool isNonExpiring = allowNonExpiring;
    final docNumCtrl = TextEditingController();
    final justifCtrl = TextEditingController(
      text: allowNonExpiring ? 'Permanent identity / KYC document (non-expiring)' : '',
    );

    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDialogState) {
          final expiryStr = selectedExpiry == null
              ? ''
              : '${selectedExpiry!.year.toString().padLeft(4, '0')}-'
                  '${selectedExpiry!.month.toString().padLeft(2, '0')}-'
                  '${selectedExpiry!.day.toString().padLeft(2, '0')}';
          final canSubmit = isNonExpiring
              ? justifCtrl.text.trim().isNotEmpty
              : selectedExpiry != null;

          return AlertDialog(
            title: const Text('Document Expiry & Details'),
            content: SingleChildScrollView(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  TextField(
                    controller: docNumCtrl,
                    decoration: const InputDecoration(
                      labelText: 'Document Number (Optional)',
                      border: OutlineInputBorder(),
                    ),
                  ),
                  const SizedBox(height: 12),
                  if (allowNonExpiring)
                    SwitchListTile(
                      contentPadding: EdgeInsets.zero,
                      title: const Text('Permanent / Non-Expiring Document'),
                      subtitle: const Text('Authorized only for permanent KYC records'),
                      value: isNonExpiring,
                      onChanged: (val) => setDialogState(() => isNonExpiring = val),
                    ),
                  if (!isNonExpiring) ...[
                    const Text(
                      'Expiry Date *',
                      style: TextStyle(fontWeight: FontWeight.bold, fontSize: 13),
                    ),
                    const SizedBox(height: 6),
                    OutlinedButton.icon(
                      onPressed: () async {
                        final picked = await showDatePicker(
                          context: ctx,
                          initialDate: selectedExpiry ?? DateTime.now().add(const Duration(days: 365)),
                          firstDate: DateTime(2000),
                          lastDate: DateTime(2100),
                        );
                        if (picked != null) {
                          setDialogState(() => selectedExpiry = picked);
                        }
                      },
                      icon: const Icon(Icons.calendar_today),
                      label: Text(expiryStr.isEmpty ? 'Select Expiry Date *' : expiryStr),
                    ),
                  ] else ...[
                    TextField(
                      controller: justifCtrl,
                      maxLines: 2,
                      onChanged: (_) => setDialogState(() {}),
                      decoration: const InputDecoration(
                        labelText: 'Non-Expiring Justification *',
                        border: OutlineInputBorder(),
                      ),
                    ),
                  ],
                ],
              ),
            ),
            actions: [
              TextButton(
                onPressed: () => Navigator.pop(ctx, false),
                child: const Text('Cancel'),
              ),
              ElevatedButton(
                onPressed: canSubmit ? () => Navigator.pop(ctx, true) : null,
                child: const Text('Upload Document'),
              ),
            ],
          );
        },
      ),
    );

    if (confirmed != true) return;

    final expiryIso = (!isNonExpiring && selectedExpiry != null)
        ? '${selectedExpiry!.year.toString().padLeft(4, '0')}-'
            '${selectedExpiry!.month.toString().padLeft(2, '0')}-'
            '${selectedExpiry!.day.toString().padLeft(2, '0')}'
        : null;

    setState(() {
      _uploadingStatus[type] = 'UPLOADING';
    });

    try {
      final repo = ref.read(authRepositoryProvider);
      await repo.uploadDocument(
        File(file.path),
        type,
        expiryDate: expiryIso,
        isNonExpiring: isNonExpiring,
        nonExpiringJustification: isNonExpiring ? justifCtrl.text.trim() : null,
        documentNumber: docNumCtrl.text.trim().isEmpty ? null : docNumCtrl.text.trim(),
      );
      if (mounted) {
        ref.invalidate(documentsProvider);
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Failed to upload $type: $e')),
        );
      }
    } finally {
      if (mounted) {
        setState(() {
          _uploadingStatus.remove(type);
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final docsAsync = ref.watch(documentsProvider);

    return Scaffold(
      appBar: AppBar(title: const Text('My Documents')),
      body: docsAsync.when(
        loading: () => const Center(child: CircularProgressIndicator()),
        error: (err, stack) => Center(
          child: Column(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              const Icon(Icons.error_outline, size: 48, color: Colors.red),
              const SizedBox(height: 16),
              Text('Error loading documents: $err', textAlign: TextAlign.center),
              const SizedBox(height: 16),
              ElevatedButton(
                onPressed: () => ref.invalidate(documentsProvider),
                child: const Text('Retry'),
              ),
            ],
          ),
        ),
        data: (docs) {
          final docMap = <String, Map<String, dynamic>>{};
          for (var d in docs) {
            if (d['category'] != null) {
              docMap[d['category']] = d as Map<String, dynamic>;
            }
          }

          return RefreshIndicator(
            onRefresh: () async {
              ref.invalidate(documentsProvider);
            },
            child: ListView.builder(
              padding: const EdgeInsets.all(16.0),
              itemCount: _requiredDocs.length,
              itemBuilder: (context, index) {
                final docDef = _requiredDocs[index];
                final type = docDef['type']!;
                final title = docDef['title']!;
                
                final docInfo = docMap[type];
                final status = docInfo?['verification_status'];
                final rejectionReason = docInfo?['rejection_reason'];
                final expiryDate = docInfo?['expiry_date']?.toString();
                final expiryStatus = docInfo?['expiry_status']?.toString();
                final fileUrl = (docInfo?['file_url'] ?? docInfo?['signed_url'] ?? docInfo?['storage_path'] ?? docInfo?['url'])?.toString();

                final isUploading = _uploadingStatus[type] == 'UPLOADING';

                IconData icon;
                Color iconColor;
                String subtitle;
                Widget? trailing;

                if (isUploading) {
                  icon = Icons.cloud_upload;
                  iconColor = Colors.blue;
                  subtitle = 'Uploading...';
                  trailing = const SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2));
                } else if (status == 'APPROVED') {
                  icon = Icons.check_circle;
                  iconColor = expiryStatus == 'EXPIRED' ? Colors.red : (expiryStatus == 'EXPIRING_SOON' ? Colors.orange : Colors.green);
                  subtitle = 'Verified';
                  trailing = expiryStatus == 'EXPIRED' || expiryStatus == 'EXPIRING_SOON'
                      ? TextButton(
                          onPressed: () => _uploadDoc(type),
                          child: const Text('Renew'),
                        )
                      : const Icon(Icons.check, color: Colors.green);
                } else if (status == 'PENDING') {
                  icon = Icons.access_time_filled;
                  iconColor = Colors.orange;
                  subtitle = 'Pending Verification';
                  trailing = const Icon(Icons.hourglass_empty, color: Colors.orange);
                } else if (status == 'REJECTED') {
                  icon = Icons.error;
                  iconColor = Colors.red;
                  subtitle = 'Rejected: ${rejectionReason ?? "Invalid document"}';
                  trailing = ElevatedButton(
                    onPressed: () => _uploadDoc(type),
                    style: ElevatedButton.styleFrom(backgroundColor: Colors.red, foregroundColor: Colors.white),
                    child: const Text('Re-upload'),
                  );
                } else {
                  icon = Icons.file_upload;
                  iconColor = Colors.grey;
                  subtitle = 'Not Uploaded';
                  trailing = ElevatedButton(
                    onPressed: () => _uploadDoc(type),
                    child: const Text('Upload'),
                  );
                }

                Color? chipColor;
                if (expiryStatus == 'EXPIRED') {
                  chipColor = Colors.red;
                } else if (expiryStatus == 'EXPIRING_SOON') {
                  chipColor = Colors.orange;
                } else if (expiryStatus == 'VALID' || expiryStatus == 'NON_EXPIRING') {
                  chipColor = Colors.green;
                }

                return Card(
                  margin: const EdgeInsets.only(bottom: 12),
                  child: ListTile(
                    leading: Icon(icon, size: 36, color: iconColor),
                    title: Text(title, style: const TextStyle(fontWeight: FontWeight.bold)),
                    subtitle: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Text(subtitle, style: TextStyle(color: status == 'REJECTED' ? Colors.red : null)),
                        if (expiryDate != null || expiryStatus != null)
                          Padding(
                            padding: const EdgeInsets.only(top: 4),
                            child: Wrap(
                              spacing: 6,
                              runSpacing: 4,
                              crossAxisAlignment: WrapCrossAlignment.center,
                              children: [
                                if (expiryStatus != null)
                                  Container(
                                    padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                                    decoration: BoxDecoration(
                                      color: (chipColor ?? Colors.grey).withValues(alpha: 0.14),
                                      borderRadius: BorderRadius.circular(8),
                                    ),
                                    child: Text(
                                      expiryStatus.replaceAll('_', ' '),
                                      style: TextStyle(
                                        fontSize: 10,
                                        fontWeight: FontWeight.bold,
                                        color: chipColor ?? Colors.grey.shade700,
                                      ),
                                    ),
                                  ),
                                if (expiryDate != null && expiryDate.isNotEmpty)
                                  Text(
                                    'Exp: ${expiryDate.split("T").first}',
                                    style: const TextStyle(fontSize: 11, color: Colors.black54),
                                  ),
                              ],
                            ),
                          ),
                      ],
                    ),
                    trailing: trailing,
                    onTap: fileUrl != null && fileUrl.isNotEmpty
                        ? () async {
                            if (fileUrl.startsWith('http') || fileUrl.startsWith('data:image/')) {
                              await VahanBottomSheet.show(
                                context,
                                title: title,
                                child: Column(
                                  children: [
                                    ImagePreview(source: fileUrl, height: 280),
                                    const SizedBox(height: 12),
                                    if (fileUrl.startsWith('http'))
                                      SecondaryButton(
                                        label: 'Open in Browser',
                                        icon: Icons.open_in_new_rounded,
                                        onPressed: () async {
                                          final uri = Uri.tryParse(fileUrl);
                                          if (uri != null) {
                                            await launchUrl(uri, mode: LaunchMode.externalApplication);
                                          }
                                        },
                                      ),
                                  ],
                                ),
                              );
                            }
                          }
                        : null,
                  ),
                );
              },
            ),
          );
        },
      ),
    );
  }
}
