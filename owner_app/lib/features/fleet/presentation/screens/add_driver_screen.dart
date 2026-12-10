import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:image_picker/image_picker.dart';
import '../../../../core/network/api_client.dart';
import '../../../../core/theme/app_colors.dart';
import '../../../../core/widgets/vahan_components.dart';
import '../../data/fleet_repository.dart';
import '../providers/fleet_provider.dart';

class AddDriverScreen extends ConsumerStatefulWidget {
  const AddDriverScreen({super.key});

  @override
  ConsumerState<AddDriverScreen> createState() => _AddDriverScreenState();
}

class _AddDriverScreenState extends ConsumerState<AddDriverScreen> {
  final _formKey = GlobalKey<FormState>();
  final _nameController = TextEditingController();
  final _phoneController = TextEditingController();
  final _licenseController = TextEditingController();
  final _validUntilController = TextEditingController();
  final _employeeIdController = TextEditingController();

  bool _isScanning = false;
  bool _isSaving = false;
  bool _showForm = false;

  @override
  void dispose() {
    _nameController.dispose();
    _phoneController.dispose();
    _licenseController.dispose();
    _validUntilController.dispose();
    _employeeIdController.dispose();
    super.dispose();
  }

  Future<void> _processImage(ImageSource source) async {
    final picker = ImagePicker();
    final picked = await picker.pickImage(source: source, imageQuality: 85);
    if (picked == null) return;

    setState(() => _isScanning = true);
    try {
      final data =
          await ref.read(fleetRepositoryProvider).uploadLicenseForOCR(picked.path);
      if (!mounted) return;
      _nameController.text = data['name']?.toString() ?? '';
      _licenseController.text = data['license_number']?.toString() ?? '';
      _validUntilController.text = data['valid_until']?.toString() ?? '';
      setState(() => _showForm = true);
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text('DL OCR failed: ${ApiException.fromDio(e).message}. Enter manually.'),
            backgroundColor: AppColors.warning,
          ),
        );
        setState(() => _showForm = true);
      }
    } finally {
      if (mounted) setState(() => _isScanning = false);
    }
  }

  Future<void> _pickValidUntilDate() async {
    final picked = await showDatePicker(
      context: context,
      initialDate: DateTime.now().add(const Duration(days: 365)),
      firstDate: DateTime(2020),
      lastDate: DateTime(2045),
    );
    if (picked != null) {
      _validUntilController.text =
          '${picked.year}-${picked.month.toString().padLeft(2, '0')}-${picked.day.toString().padLeft(2, '0')}';
    }
  }

  Future<void> _submitDriver() async {
    if (!(_formKey.currentState?.validate() ?? false)) return;
    if (_isSaving) return;

    setState(() => _isSaving = true);
    try {
      await ref.read(fleetRepositoryProvider).addDriver({
        'name': _nameController.text.trim(),
        'phone_number': _phoneController.text.trim(),
        if (_licenseController.text.trim().isNotEmpty)
          'license_number': _licenseController.text.trim().toUpperCase(),
        if (_validUntilController.text.trim().isNotEmpty)
          'license_valid_until': _validUntilController.text.trim(),
        if (_employeeIdController.text.trim().isNotEmpty)
          'employee_id': _employeeIdController.text.trim(),
      });
      ref.invalidate(driversProvider);
      if (mounted) {
        Navigator.of(context).pop();
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text(
              'Driver added (pending document upload & verification before activation)',
            ),
          ),
        );
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(ApiException.fromDio(e).message),
            backgroundColor: AppColors.error,
          ),
        );
      }
    } finally {
      if (mounted) setState(() => _isSaving = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Add Fleet Driver')),
      body: _showForm
          ? Form(
              key: _formKey,
              child: ListView(
                padding: const EdgeInsets.all(16),
                children: [
                  Container(
                    padding: const EdgeInsets.all(12),
                    margin: const EdgeInsets.only(bottom: 12),
                    decoration: BoxDecoration(
                      color: AppColors.info.withValues(alpha: 0.08),
                      borderRadius: BorderRadius.circular(12),
                    ),
                    child: const Text(
                      'Policy: Newly registered drivers remain INACTIVE until KYC documents are uploaded and approved.',
                      style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600),
                    ),
                  ),
                  VahanCard(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        TextFormField(
                          controller: _nameController,
                          decoration:
                              const InputDecoration(labelText: 'Driver Full Name *'),
                          validator: (v) => (v == null || v.trim().length < 2)
                              ? 'Driver name is required'
                              : null,
                        ),
                        const SizedBox(height: 12),
                        TextFormField(
                          controller: _phoneController,
                          keyboardType: TextInputType.phone,
                          decoration: const InputDecoration(
                            labelText: 'Mobile Number *',
                            hintText: '+919876543210',
                          ),
                          validator: (v) => (v == null || v.trim().length < 10)
                              ? 'Valid mobile number required'
                              : null,
                        ),
                        const SizedBox(height: 12),
                        TextFormField(
                          controller: _licenseController,
                          textCapitalization: TextCapitalization.characters,
                          decoration: const InputDecoration(
                            labelText: 'Driving Licence Number',
                          ),
                        ),
                        const SizedBox(height: 12),
                        TextFormField(
                          controller: _validUntilController,
                          readOnly: true,
                          onTap: _pickValidUntilDate,
                          decoration: const InputDecoration(
                            labelText: 'Licence Expiry Date (YYYY-MM-DD)',
                            suffixIcon: Icon(Icons.calendar_today_outlined),
                          ),
                        ),
                        const SizedBox(height: 12),
                        TextFormField(
                          controller: _employeeIdController,
                          decoration: const InputDecoration(
                            labelText: 'Employee Code (Optional)',
                          ),
                        ),
                        const SizedBox(height: 20),
                        ElevatedButton(
                          onPressed: _isSaving ? null : _submitDriver,
                          child: _isSaving
                              ? const SizedBox(
                                  width: 20,
                                  height: 20,
                                  child: CircularProgressIndicator(
                                      strokeWidth: 2, color: Colors.white),
                                )
                              : const Text('Register Driver'),
                        ),
                      ],
                    ),
                  ),
                ],
              ),
            )
          : Center(
              child: Padding(
                padding: const EdgeInsets.all(24),
                child: Column(
                  mainAxisAlignment: MainAxisAlignment.center,
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    ElevatedButton.icon(
                      onPressed: _isScanning
                          ? null
                          : () => _processImage(ImageSource.camera),
                      icon: const Icon(Icons.camera_alt_outlined),
                      label: const Text('Scan Driving Licence'),
                    ),
                    const SizedBox(height: 12),
                    OutlinedButton.icon(
                      onPressed: _isScanning
                          ? null
                          : () => _processImage(ImageSource.gallery),
                      icon: const Icon(Icons.photo_library_outlined),
                      label: const Text('Upload Licence from Gallery'),
                    ),
                    const SizedBox(height: 12),
                    TextButton.icon(
                      onPressed: () => setState(() => _showForm = true),
                      icon: const Icon(Icons.edit_note_rounded),
                      label: const Text('Enter Driver Details Manually'),
                    ),
                    if (_isScanning) ...[
                      const SizedBox(height: 20),
                      const Center(child: CircularProgressIndicator()),
                    ],
                  ],
                ),
              ),
            ),
    );
  }
}
