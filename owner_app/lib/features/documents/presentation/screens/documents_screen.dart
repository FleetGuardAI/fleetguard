import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:image_picker/image_picker.dart';
import 'package:intl/intl.dart';
import 'package:url_launcher/url_launcher.dart';
import '../../../../core/theme/app_colors.dart';
import '../../../../core/widgets/empty_state_widget.dart';
import '../../../../core/widgets/error_state_widget.dart';
import '../../../../core/widgets/glass_card.dart';
import '../../../../features/fleet/presentation/providers/fleet_provider.dart';
import '../../data/documents_repository.dart';
import '../providers/documents_provider.dart';

class OwnerDocumentsScreen extends ConsumerStatefulWidget {
  const OwnerDocumentsScreen({super.key});

  @override
  ConsumerState<OwnerDocumentsScreen> createState() => _OwnerDocumentsScreenState();
}

class _OwnerDocumentsScreenState extends ConsumerState<OwnerDocumentsScreen> {
  static const List<String> _filters = [
    'ALL',
    'EXPIRED',
    'EXPIRING_SOON',
    'PENDING',
    'VALID',
  ];

  void _refreshAll() {
    ref.invalidate(ownerDocumentExpirySummaryProvider);
    ref.invalidate(ownerDocumentsListProvider);
  }

  Future<void> _uploadDocumentDialog() async {
    final source = await showModalBottomSheet<ImageSource>(
      context: context,
      builder: (ctx) => SafeArea(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const ListTile(
              title: Text('Select Document Source', style: TextStyle(fontWeight: FontWeight.w700)),
            ),
            ListTile(
              leading: const Icon(Icons.camera_alt_outlined),
              title: const Text('Take Photo with Camera'),
              onTap: () => Navigator.of(ctx).pop(ImageSource.camera),
            ),
            ListTile(
              leading: const Icon(Icons.photo_library_outlined),
              title: const Text('Choose from Gallery'),
              onTap: () => Navigator.of(ctx).pop(ImageSource.gallery),
            ),
          ],
        ),
      ),
    );
    if (source == null || !mounted) return;

    final picker = ImagePicker();
    final file = await picker.pickImage(source: source, imageQuality: 85);
    if (file == null || !mounted) return;

    final nameCtrl = TextEditingController();
    final docNumCtrl = TextEditingController();
    final justifCtrl = TextEditingController();
    String targetType = 'VEHICLE';
    String category = 'VEHICLE_INSURANCE';
    String targetId = '';
    bool isNonExpiring = false;
    DateTime? selectedExpiry;
    bool submitting = false;

    final vehicles = await ref.read(vehiclesProvider.future);
    final drivers = await ref.read(driversProvider.future);
    if (!mounted) return;
    if (vehicles.isNotEmpty) {
      targetId = vehicles.first.id.toString();
    }

    await showDialog(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDialogState) {
          final targetItems = targetType == 'VEHICLE'
              ? vehicles.map((v) => DropdownMenuItem(value: v.id.toString(), child: Text(v.licensePlate))).toList()
              : drivers.map((d) => DropdownMenuItem(value: d.id.toString(), child: Text(d.name))).toList();
          final expiryStr = selectedExpiry != null ? DateFormat('yyyy-MM-dd').format(selectedExpiry!) : '';
          final canSubmit = targetId.isNotEmpty &&
              nameCtrl.text.trim().isNotEmpty &&
              (isNonExpiring ? justifCtrl.text.trim().isNotEmpty : selectedExpiry != null);

          return AlertDialog(
            title: const Text('Upload Compliance Document'),
            content: SingleChildScrollView(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  TextField(
                    controller: nameCtrl,
                    onChanged: (_) => setDialogState(() {}),
                    decoration: const InputDecoration(labelText: 'Document Title *', border: OutlineInputBorder()),
                  ),
                  const SizedBox(height: 10),
                  DropdownButtonFormField<String>(
                    initialValue: targetType,
                    decoration: const InputDecoration(labelText: 'Entity Type', border: OutlineInputBorder()),
                    items: const [
                      DropdownMenuItem(value: 'VEHICLE', child: Text('Vehicle')),
                      DropdownMenuItem(value: 'DRIVER', child: Text('Driver')),
                    ],
                    onChanged: (v) {
                      if (v == null) return;
                      setDialogState(() {
                        targetType = v;
                        if (v == 'VEHICLE') {
                          category = 'VEHICLE_INSURANCE';
                          targetId = vehicles.isNotEmpty ? vehicles.first.id.toString() : '';
                        } else {
                          category = 'DRIVER_LICENSE';
                          targetId = drivers.isNotEmpty ? drivers.first.id.toString() : '';
                        }
                      });
                    },
                  ),
                  const SizedBox(height: 10),
                  if (targetItems.isNotEmpty)
                    DropdownButtonFormField<String>(
                      initialValue: targetItems.any((e) => e.value == targetId) ? targetId : null,
                      decoration: InputDecoration(labelText: 'Select $targetType *', border: const OutlineInputBorder()),
                      items: targetItems,
                      onChanged: (v) {
                        if (v != null) setDialogState(() => targetId = v);
                      },
                    ),
                  const SizedBox(height: 10),
                  DropdownButtonFormField<String>(
                    initialValue: category,
                    decoration: const InputDecoration(labelText: 'Category', border: OutlineInputBorder()),
                    items: const [
                      DropdownMenuItem(value: 'VEHICLE_INSURANCE', child: Text('Vehicle Insurance')),
                      DropdownMenuItem(value: 'VEHICLE_FITNESS', child: Text('Fitness Certificate')),
                      DropdownMenuItem(value: 'VEHICLE_PUC', child: Text('PUC')),
                      DropdownMenuItem(value: 'VEHICLE_PERMIT', child: Text('National / State Permit')),
                      DropdownMenuItem(value: 'VEHICLE_RC', child: Text('Registration Certificate (RC)')),
                      DropdownMenuItem(value: 'DRIVER_LICENSE', child: Text('Driving License')),
                      DropdownMenuItem(value: 'DRIVER_KYC', child: Text('Driver KYC / ID')),
                    ],
                    onChanged: (v) {
                      if (v != null) setDialogState(() => category = v);
                    },
                  ),
                  const SizedBox(height: 10),
                  TextField(
                    controller: docNumCtrl,
                    decoration: const InputDecoration(labelText: 'Document Number', border: OutlineInputBorder()),
                  ),
                  const SizedBox(height: 8),
                  SwitchListTile(
                    contentPadding: EdgeInsets.zero,
                    title: const Text('Authorized Non-Expiring'),
                    value: isNonExpiring,
                    onChanged: (val) => setDialogState(() => isNonExpiring = val),
                  ),
                  if (!isNonExpiring)
                    OutlinedButton.icon(
                      onPressed: () async {
                        final picked = await showDatePicker(
                          context: ctx,
                          initialDate: selectedExpiry ?? DateTime.now().add(const Duration(days: 365)),
                          firstDate: DateTime(2000),
                          lastDate: DateTime(2100),
                        );
                        if (picked != null) setDialogState(() => selectedExpiry = picked);
                      },
                      icon: const Icon(Icons.calendar_today),
                      label: Text(expiryStr.isEmpty ? 'Select Expiry Date *' : 'Expiry: $expiryStr'),
                    )
                  else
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
              ),
            ),
            actions: [
              TextButton(onPressed: submitting ? null : () => Navigator.pop(ctx), child: const Text('Cancel')),
              ElevatedButton(
                onPressed: (!canSubmit || submitting)
                    ? null
                    : () async {
                        setDialogState(() => submitting = true);
                        try {
                          await ref.read(ownerDocumentsRepositoryProvider).uploadDocument(
                            filePath: file.path,
                            name: nameCtrl.text.trim(),
                            category: category,
                            targetType: targetType,
                            targetId: targetId,
                            expiryDate: !isNonExpiring ? expiryStr : null,
                            isNonExpiring: isNonExpiring,
                            nonExpiringJustification: isNonExpiring ? justifCtrl.text.trim() : null,
                            documentNumber: docNumCtrl.text.trim(),
                          );
                          _refreshAll();
                          if (mounted) {
                            Navigator.pop(ctx);
                            ScaffoldMessenger.of(context).showSnackBar(
                              const SnackBar(content: Text('Document uploaded'), backgroundColor: Colors.green),
                            );
                          }
                        } catch (e) {
                          setDialogState(() => submitting = false);
                          if (mounted) {
                            ScaffoldMessenger.of(context).showSnackBar(
                              SnackBar(content: Text('$e'), backgroundColor: Colors.red),
                            );
                          }
                        }
                      },
                child: submitting
                    ? const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2))
                    : const Text('Upload'),
              ),
            ],
          );
        },
      ),
    );
  }

  Future<void> _editExpiryDialog(Map<String, dynamic> doc) async {
    DateTime? selectedExpiry = DateTime.tryParse(doc['expiry_date']?.toString() ?? '');
    bool isNonExpiring = doc['is_non_expiring'] == true;
    final justifCtrl = TextEditingController(text: doc['non_expiring_justification']?.toString() ?? '');

    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDialogState) {
          final expiryStr = selectedExpiry != null ? DateFormat('yyyy-MM-dd').format(selectedExpiry!) : '';
          return AlertDialog(
            title: Text('Update Expiry — ${doc['name'] ?? 'Document'}'),
            content: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                SwitchListTile(
                  contentPadding: EdgeInsets.zero,
                  title: const Text('Authorized Non-Expiring'),
                  value: isNonExpiring,
                  onChanged: (v) => setDialogState(() => isNonExpiring = v),
                ),
                if (!isNonExpiring)
                  OutlinedButton.icon(
                    onPressed: () async {
                      final picked = await showDatePicker(
                        context: ctx,
                        initialDate: selectedExpiry ?? DateTime.now().add(const Duration(days: 365)),
                        firstDate: DateTime(2000),
                        lastDate: DateTime(2100),
                      );
                      if (picked != null) setDialogState(() => selectedExpiry = picked);
                    },
                    icon: const Icon(Icons.calendar_today),
                    label: Text(expiryStr.isEmpty ? 'Select Expiry Date *' : expiryStr),
                  )
                else
                  TextField(
                    controller: justifCtrl,
                    maxLines: 2,
                    decoration: const InputDecoration(
                      labelText: 'Non-Expiring Justification *',
                      border: OutlineInputBorder(),
                    ),
                  ),
              ],
            ),
              actions: [
                TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
                ElevatedButton(
                  onPressed: (isNonExpiring ? justifCtrl.text.trim().isNotEmpty : selectedExpiry != null)
                      ? () => Navigator.pop(ctx, true)
                      : null,
                  child: const Text('Save'),
                ),
              ],
          );
        },
      ),
    );
    if (confirmed != true) return;

    try {
      await ref.read(ownerDocumentsRepositoryProvider).updateDocumentExpiry(
        doc['id'].toString(),
        expiryDate: !isNonExpiring && selectedExpiry != null ? DateFormat('yyyy-MM-dd').format(selectedExpiry!) : null,
        isNonExpiring: isNonExpiring,
        nonExpiringJustification: isNonExpiring ? justifCtrl.text.trim() : null,
      );
      _refreshAll();
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Document expiry updated'), backgroundColor: Colors.green),
        );
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('$e'), backgroundColor: Colors.red));
      }
    }
  }

  Future<void> _rejectDocDialog(Map<String, dynamic> doc) async {
    final reasonCtrl = TextEditingController();
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Reject Document'),
        content: TextField(
          controller: reasonCtrl,
          maxLines: 2,
          decoration: const InputDecoration(labelText: 'Rejection Reason *', border: OutlineInputBorder()),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          ElevatedButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Reject')),
        ],
      ),
    );
    if (confirmed != true || reasonCtrl.text.trim().isEmpty) return;

    try {
      await ref.read(ownerDocumentsRepositoryProvider).verifyDocument(
        doc['id'].toString(),
        status: 'REJECTED',
        rejectionReason: reasonCtrl.text.trim(),
      );
      _refreshAll();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('$e'), backgroundColor: Colors.red));
      }
    }
  }

  Color _expiryColor(String status) {
    switch (status.toUpperCase()) {
      case 'EXPIRED':
        return AppColors.statusRed;
      case 'EXPIRING_SOON':
        return AppColors.statusAmber;
      case 'VALID':
      case 'NON_EXPIRING':
        return AppColors.statusGreen;
      default:
        return AppColors.coolGray;
    }
  }

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final summaryAsync = ref.watch(ownerDocumentExpirySummaryProvider);
    final docsAsync = ref.watch(ownerDocumentsListProvider);
    final selectedFilter = ref.watch(docFilterProvider);

    return Scaffold(
      backgroundColor: isDark ? AppColors.darkBackground : AppColors.lightBackground,
      appBar: AppBar(
        title: Text('Documents & Expiry', style: TextStyle(color: isDark ? AppColors.darkOnSurface : AppColors.lightOnSurface)),
        backgroundColor: isDark ? AppColors.darkCardBackground : AppColors.lightCardBackground,
        actions: [
          IconButton(
            icon: const Icon(Icons.notifications_active_outlined),
            tooltip: 'Run Expiry Check',
            onPressed: () async {
              try {
                final res = await ref.read(ownerDocumentsRepositoryProvider).sweepExpiry();
                _refreshAll();
                if (mounted) {
                  ScaffoldMessenger.of(context).showSnackBar(
                    SnackBar(content: Text('Expiry check complete: ${res['alerts_sent'] ?? 0} alerts queued')),
                  );
                }
              } catch (e) {
                if (mounted) {
                  ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('$e'), backgroundColor: Colors.red));
                }
              }
            },
          ),
          IconButton(icon: const Icon(Icons.refresh), onPressed: _refreshAll),
        ],
      ),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          summaryAsync.when(
            data: (sum) => GlassCard(
              padding: const EdgeInsets.all(16),
              child: Row(
                mainAxisAlignment: MainAxisAlignment.spaceAround,
                children: [
                  _kpi('Expired', '${sum['expired'] ?? 0}', AppColors.statusRed),
                  _kpi('Expiring Soon', '${sum['expiring_soon'] ?? 0}', AppColors.statusAmber),
                  _kpi('Valid', '${sum['valid'] ?? 0}', AppColors.statusGreen),
                  _kpi('Pending', '${sum['pending_verification'] ?? 0}', AppColors.primary),
                ],
              ),
            ),
            loading: () => const LinearProgressIndicator(),
            error: (_, __) => const SizedBox.shrink(),
          ),
          const SizedBox(height: 16),
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: Row(
              children: _filters.map((f) {
                return Padding(
                  padding: const EdgeInsets.only(right: 8),
                  child: ChoiceChip(
                    label: Text(f.replaceAll('_', ' '), style: const TextStyle(fontSize: 12)),
                    selected: selectedFilter == f,
                    onSelected: (_) => ref.read(docFilterProvider.notifier).state = f,
                  ),
                );
              }).toList(),
            ),
          ),
          const SizedBox(height: 16),
          docsAsync.when(
            data: (docs) {
              if (docs.isEmpty) {
                return const EmptyStateWidget(
                  icon: Icons.folder_open,
                  title: 'No Documents Found',
                  message: 'Upload vehicle or driver compliance documents.',
                );
              }
              return Column(
                children: docs.map((doc) {
                  final expStatus = (doc['expiry_status'] ?? 'VALID').toString().toUpperCase();
                  final verStatus = (doc['verification_status'] ?? 'PENDING').toString().toUpperCase();
                  final expDate = doc['expiry_date']?.toString().split('T').first;
                  final fileUrl = (doc['storage_path'] ?? doc['file_url'] ?? doc['url'])?.toString();
                  final isPending = verStatus == 'PENDING';

                  return Padding(
                    padding: const EdgeInsets.only(bottom: 12),
                    child: GlassCard(
                      padding: const EdgeInsets.all(16),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Row(
                            mainAxisAlignment: MainAxisAlignment.spaceBetween,
                            children: [
                              Expanded(
                                child: Text(
                                  doc['name']?.toString() ?? doc['category']?.toString() ?? 'Document',
                                  style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 15),
                                ),
                              ),
                              Container(
                                padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                                decoration: BoxDecoration(
                                  color: _expiryColor(expStatus).withValues(alpha: 0.14),
                                  borderRadius: BorderRadius.circular(8),
                                ),
                                child: Text(
                                  expStatus.replaceAll('_', ' '),
                                  style: TextStyle(fontSize: 11, fontWeight: FontWeight.bold, color: _expiryColor(expStatus)),
                                ),
                              ),
                            ],
                          ),
                          const SizedBox(height: 6),
                          Text(
                            '${doc['target_type'] ?? 'ENTITY'} #${doc['target_id'] ?? ''} • ${doc['category'] ?? ''}',
                            style: TextStyle(fontSize: 12, color: isDark ? AppColors.darkOnSurfaceVariant : AppColors.lightOnSurfaceVariant),
                          ),
                          const SizedBox(height: 4),
                          Text(
                            'Verification: $verStatus${expDate != null ? ' • Expiry: $expDate' : ' • Non-Expiring'}',
                            style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w500),
                          ),
                          const SizedBox(height: 10),
                          Wrap(
                            spacing: 8,
                            runSpacing: 8,
                            children: [
                              if (fileUrl != null && fileUrl.startsWith('http'))
                                OutlinedButton.icon(
                                  onPressed: () async {
                                    final uri = Uri.tryParse(fileUrl);
                                    if (uri != null) {
                                      await launchUrl(uri, mode: LaunchMode.externalApplication);
                                    }
                                  },
                                  icon: const Icon(Icons.visibility, size: 16),
                                  label: const Text('View'),
                                ),
                              OutlinedButton.icon(
                                onPressed: () => _editExpiryDialog(doc),
                                icon: const Icon(Icons.edit_calendar, size: 16),
                                label: const Text('Edit Expiry'),
                              ),
                              if (isPending) ...[
                                ElevatedButton(
                                  style: ElevatedButton.styleFrom(backgroundColor: AppColors.statusGreen, foregroundColor: Colors.white),
                                  onPressed: () async {
                                    try {
                                      await ref.read(ownerDocumentsRepositoryProvider).verifyDocument(
                                        doc['id'].toString(),
                                        status: 'APPROVED',
                                      );
                                      _refreshAll();
                                    } catch (e) {
                                      if (mounted) {
                                        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('$e'), backgroundColor: Colors.red));
                                      }
                                    }
                                  },
                                  child: const Text('Approve'),
                                ),
                                ElevatedButton(
                                  style: ElevatedButton.styleFrom(backgroundColor: AppColors.statusRed, foregroundColor: Colors.white),
                                  onPressed: () => _rejectDocDialog(doc),
                                  child: const Text('Reject'),
                                ),
                              ],
                            ],
                          ),
                        ],
                      ),
                    ),
                  );
                }).toList(),
              );
            },
            loading: () => const Center(child: CircularProgressIndicator()),
            error: (err, _) => ErrorStateWidget(message: 'Failed to load documents: $err', onRetry: _refreshAll),
          ),
          const SizedBox(height: 80),
        ],
      ),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: _uploadDocumentDialog,
        backgroundColor: AppColors.primary,
        icon: const Icon(Icons.upload_file, color: Colors.white),
        label: const Text('Upload Doc', style: TextStyle(color: Colors.white)),
      ),
    );
  }

  Widget _kpi(String label, String value, Color color) {
    return Column(
      children: [
        Text(value, style: TextStyle(fontSize: 18, fontWeight: FontWeight.bold, color: color)),
        const SizedBox(height: 2),
        Text(label, style: const TextStyle(fontSize: 11, color: Colors.grey)),
      ],
    );
  }
}
