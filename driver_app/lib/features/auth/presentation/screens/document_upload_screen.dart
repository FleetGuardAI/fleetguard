import 'dart:io';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:image_picker/image_picker.dart';
import 'package:intl/intl.dart';

import '../../../../core/config/theme/app_colors.dart';
import '../../../../core/widgets/vahan_widgets.dart';
import '../../data/auth_repository.dart';

class DocumentUploadScreen extends ConsumerStatefulWidget {
  const DocumentUploadScreen({super.key});

  @override
  ConsumerState<DocumentUploadScreen> createState() => _DocumentUploadScreenState();
}

class _DocumentUploadScreenState extends ConsumerState<DocumentUploadScreen> {
  Map<String, Map<String, dynamic>> _documents = {};
  bool _isLoading = true;

  final List<Map<String, dynamic>> _docSpecs = const [
    {
      'type': 'license_front',
      'title': 'Driving License (Front)',
      'required': true,
      'needsExpiry': true,
    },
    {
      'type': 'license_back',
      'title': 'Driving License (Back)',
      'required': true,
      'needsExpiry': true,
    },
    {
      'type': 'aadhaar_front',
      'title': 'Aadhaar Card (Front)',
      'required': true,
      'needsExpiry': false,
    },
    {
      'type': 'aadhaar_back',
      'title': 'Aadhaar Card (Back)',
      'required': true,
      'needsExpiry': false,
    },
    {
      'type': 'pan_card',
      'title': 'PAN Card (Optional)',
      'required': false,
      'needsExpiry': false,
    },
  ];

  @override
  void initState() {
    super.initState();
    _loadDocuments();
  }

  Future<void> _loadDocuments() async {
    try {
      final repo = ref.read(authRepositoryProvider);
      final docs = await repo.getDocuments();
      final newDocs = <String, Map<String, dynamic>>{};
      for (final d in docs) {
        if (d is Map && d['category'] != null) {
          newDocs[d['category'].toString()] = Map<String, dynamic>.from(d);
        }
      }
      if (!mounted) return;
      setState(() {
        _documents = newDocs;
        _isLoading = false;
      });
    } catch (e) {
      if (mounted) {
        setState(() => _isLoading = false);
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Failed to load documents: $e')),
        );
      }
    }
  }

  bool get _allRequiredUploaded {
    for (final spec in _docSpecs) {
      if (spec['required'] != true) continue;
      final status = _documents[spec['type']]?['verification_status']?.toString();
      if (status == null || status == 'REJECTED') {
        return false;
      }
    }
    return true;
  }

  Future<void> _startUploadFlow(Map<String, dynamic> spec) async {
    final type = spec['type'].toString();
    final title = spec['title'].toString();
    final needsExpiry = spec['needsExpiry'] == true;

    final source = await VahanBottomSheet.show<ImageSource>(
      context,
      title: 'Upload $title',
      subtitle: 'Choose camera or gallery',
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
    final picked = await picker.pickImage(source: source, imageQuality: 78);
    if (picked == null || !mounted) return;

    String? expiryDateIso;
    bool isNonExpiring = false;
    String? docNumber;

    final metadata = await _promptMetadata(
      title: title,
      needsExpiry: needsExpiry,
    );
    if (metadata == null || !mounted) return;
    expiryDateIso = metadata['expiryDate'] as String?;
    isNonExpiring = metadata['isNonExpiring'] == true;
    docNumber = metadata['docNumber'] as String?;

    setState(() {
      _documents[type] = {'local_state': 'UPLOADING'};
    });

    try {
      final repo = ref.read(authRepositoryProvider);
      await repo.uploadDocument(
        File(picked.path),
        type,
        expiryDate: expiryDateIso,
        isNonExpiring: isNonExpiring,
        nonExpiringJustification: isNonExpiring ? 'Government Lifetime KYC Document' : null,
        documentNumber: docNumber,
      );
      await _loadDocuments();
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('$title uploaded!'), backgroundColor: AppColors.success),
        );
      }
    } catch (e) {
      if (!mounted) return;
      setState(() => _documents.remove(type));
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Upload failed: $e'), backgroundColor: AppColors.error),
      );
    }
  }

  Future<Map<String, dynamic>?> _promptMetadata({
    required String title,
    required bool needsExpiry,
  }) async {
    DateTime? selectedExpiry;
    bool nonExpiring = !needsExpiry;
    final numController = TextEditingController();

    final result = await VahanBottomSheet.show<Map<String, dynamic>>(
      context,
      title: '$title Details',
      subtitle: needsExpiry
          ? 'Driving License expiry date is mandatory for compliance.'
          : 'Optionally record the document number and validity.',
      child: StatefulBuilder(
        builder: (ctx, setSheetState) {
          return Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              TextField(
                controller: numController,
                decoration: const InputDecoration(
                  labelText: 'Document Number (Optional)',
                  prefixIcon: Icon(Icons.badge_outlined),
                ),
              ),
              const SizedBox(height: 14),
              InkWell(
                onTap: nonExpiring
                    ? null
                    : () async {
                        final picked = await showDatePicker(
                          context: ctx,
                          initialDate: DateTime.now().add(const Duration(days: 365)),
                          firstDate: DateTime.now(),
                          lastDate: DateTime.now().add(const Duration(days: 365 * 30)),
                        );
                        if (picked != null) {
                          setSheetState(() => selectedExpiry = picked);
                        }
                      },
                child: InputDecorator(
                  decoration: InputDecoration(
                    labelText: needsExpiry ? 'Expiry Date *' : 'Expiry Date (Optional)',
                    prefixIcon: const Icon(Icons.calendar_today_rounded),
                  ),
                  child: Text(
                    nonExpiring
                        ? 'Lifetime / Non-Expiring'
                        : (selectedExpiry != null
                            ? DateFormat('yyyy-MM-dd').format(selectedExpiry!)
                            : 'Tap to select expiry date'),
                    style: TextStyle(
                      color: (needsExpiry && selectedExpiry == null)
                          ? AppColors.coolGray
                          : AppColors.ink,
                    ),
                  ),
                ),
              ),
              if (!needsExpiry)
                CheckboxListTile(
                  value: nonExpiring,
                  contentPadding: EdgeInsets.zero,
                  title: const Text('Lifetime / Non-expiring ID', style: TextStyle(fontSize: 13.5)),
                  onChanged: (v) => setSheetState(() => nonExpiring = v ?? true),
                ),
              const SizedBox(height: 16),
              PrimaryButton(
                label: 'Confirm & Upload',
                onPressed: () {
                  if (needsExpiry && selectedExpiry == null) {
                    ScaffoldMessenger.of(context).showSnackBar(
                      const SnackBar(
                        content: Text('Please select the Driving License expiry date.'),
                        backgroundColor: AppColors.error,
                      ),
                    );
                    return;
                  }
                  Navigator.pop(ctx, {
                    'expiryDate': selectedExpiry != null
                        ? DateFormat('yyyy-MM-dd').format(selectedExpiry!)
                        : null,
                    'isNonExpiring': nonExpiring,
                    'docNumber': numController.text.trim(),
                  });
                },
              ),
            ],
          );
        },
      ),
    );
    return result;
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: const VahanAppHeader(
        title: 'KYC Documents',
        subtitle: 'Mandatory Driving License & Aadhaar Verification',
      ),
      body: _isLoading
          ? const LoadingState(message: 'Loading your uploaded documents...')
          : Column(
              children: [
                Expanded(
                  child: ListView(
                    padding: const EdgeInsets.all(16),
                    children: [
                      InformationCard(
                        gradient: AppColors.softGreenGradient,
                        borderColor: AppColors.mintBorder,
                        margin: const EdgeInsets.only(bottom: 16),
                        child: const Row(
                          children: [
                            Icon(Icons.verified_user_outlined, color: AppColors.primaryDark, size: 28),
                            SizedBox(width: 12),
                            Expanded(
                              child: Text(
                                'Upload clear photos of your Driving License (with expiry date) and Aadhaar Card. Fleet admin approval is required before trips unlock.',
                                style: TextStyle(fontSize: 13, color: AppColors.ink, height: 1.4),
                              ),
                            ),
                          ],
                        ),
                      ),
                      ..._docSpecs.map((spec) {
                        final type = spec['type'].toString();
                        final docInfo = _documents[type];
                        final isUploading = docInfo?['local_state'] == 'UPLOADING';
                        final status = isUploading
                            ? 'PENDING'
                            : (docInfo?['verification_status']?.toString() ?? 'MISSING');
                        return DocumentCard(
                          title: spec['title'].toString(),
                          status: status,
                          documentNumber: docInfo?['document_number']?.toString(),
                          expiryDate: docInfo?['expiry_date']?.toString(),
                          expiryStatus: docInfo?['expiry_status']?.toString(),
                          rejectionReason: docInfo?['rejection_reason']?.toString(),
                          onUploadTap: isUploading || status == 'APPROVED'
                              ? null
                              : () => _startUploadFlow(spec),
                        );
                      }),
                    ],
                  ),
                ),
                Container(
                  padding: const EdgeInsets.fromLTRB(16, 12, 16, 20),
                  decoration: BoxDecoration(
                    color: Colors.white,
                    border: Border(top: BorderSide(color: AppColors.lightBorder)),
                  ),
                  child: PrimaryButton(
                    label: 'Next: Selfie Verification',
                    icon: Icons.face_retouching_natural_rounded,
                    onPressed: _allRequiredUploaded ? () => context.go('/auth/selfie-verify') : null,
                  ),
                ),
              ],
            ),
    );
  }
}
