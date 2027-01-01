import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:image_picker/image_picker.dart';
import '../../../../core/network/api_client.dart';
import '../../../../core/theme/app_colors.dart';
import '../../../../core/widgets/vahan_components.dart';
import '../../data/fleet_repository.dart';
import '../providers/fleet_provider.dart';

class AddTruckScreen extends ConsumerStatefulWidget {
  const AddTruckScreen({super.key});

  @override
  ConsumerState<AddTruckScreen> createState() => _AddTruckScreenState();
}

class _AddTruckScreenState extends ConsumerState<AddTruckScreen> {
  final _formKey = GlobalKey<FormState>();
  final _regController = TextEditingController();
  final _manufacturerController = TextEditingController();
  final _modelController = TextEditingController();
  final _yearController = TextEditingController(text: '${DateTime.now().year}');
  final _tankController = TextEditingController(text: '400');
  final _expectedMileageController = TextEditingController();
  final _odometerController = TextEditingController();
  final _chassisController = TextEditingController();
  final _engineController = TextEditingController();
  final _insuranceExpiryController = TextEditingController();
  final _fitnessExpiryController = TextEditingController();
  final _pucExpiryController = TextEditingController();
  final _permitExpiryController = TextEditingController();

  String _fuelType = 'DIESEL';
  String _vehicleType = 'HEAVY_TRUCK';
  String _ownershipType = 'OWNED';
  String? _rcStagedUploadId;
  Uint8List? _rcLocalBytes;
  bool _isScanning = false;
  bool _isSaving = false;

  static const _fuelOptions = ['DIESEL', 'PETROL', 'CNG', 'ELECTRIC'];

  @override
  void dispose() {
    _regController.dispose();
    _manufacturerController.dispose();
    _modelController.dispose();
    _yearController.dispose();
    _tankController.dispose();
    _expectedMileageController.dispose();
    _odometerController.dispose();
    _chassisController.dispose();
    _engineController.dispose();
    _insuranceExpiryController.dispose();
    _fitnessExpiryController.dispose();
    _pucExpiryController.dispose();
    _permitExpiryController.dispose();
    super.dispose();
  }

  Future<void> _processImage(ImageSource source) async {
    if (kIsWeb) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Camera OCR scan is available on the Android app — enter RC details manually in web preview.'),
        ),
      );
      return;
    }
    final picker = ImagePicker();
    final pickedFile = await picker.pickImage(source: source, imageQuality: 85);
    if (pickedFile == null) return;
    final bytes = await pickedFile.readAsBytes();

    setState(() => _isScanning = true);
    try {
      final data =
          await ref.read(fleetRepositoryProvider).uploadRCForOCR(pickedFile.path);
      if (!mounted) return;

      final reg =
          data['registration_number']?.toString() ?? data['license_plate']?.toString() ?? '';
      if (reg.isNotEmpty) _regController.text = reg;

      final make =
          data['manufacturer']?.toString() ?? data['maker']?.toString() ?? data['make']?.toString() ?? '';
      if (make.isNotEmpty) _manufacturerController.text = make;

      final model = data['model']?.toString() ?? '';
      if (model.isNotEmpty) _modelController.text = model;

      if (data['year'] != null) {
        _yearController.text = data['year'].toString();
      }
      if (data['fuel_type'] != null) {
        final f = data['fuel_type'].toString().toUpperCase();
        if (_fuelOptions.contains(f)) {
          _fuelType = f;
        }
      }
      final chassis = data['chassis_number']?.toString() ?? data['vin']?.toString() ?? '';
      if (chassis.isNotEmpty) _chassisController.text = chassis;

      final engine = data['engine_number']?.toString() ?? '';
      if (engine.isNotEmpty) _engineController.text = engine;

      setState(() {
        _rcStagedUploadId = data['upload_id']?.toString();
        _rcLocalBytes = bytes;
      });
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('RC uploaded & fields auto-filled — save vehicle to link permanently.'),
        ),
      );
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text('RC Scan failed: ${ApiException.fromDio(e).message}. You can enter manually.'),
            backgroundColor: AppColors.warning,
          ),
        );
      }
    } finally {
      if (mounted) setState(() => _isScanning = false);
    }
  }

  Future<void> _pickDate(TextEditingController controller) async {
    final initial = DateTime.tryParse(controller.text.trim()) ??
        DateTime.now().add(const Duration(days: 180));
    final picked = await showDatePicker(
      context: context,
      initialDate: initial,
      firstDate: DateTime(2020),
      lastDate: DateTime(2045),
    );
    if (picked != null) {
      controller.text =
          '${picked.year}-${picked.month.toString().padLeft(2, '0')}-${picked.day.toString().padLeft(2, '0')}';
    }
  }

  Future<void> _submitTruck() async {
    if (!(_formKey.currentState?.validate() ?? false)) return;
    if (_isSaving) return;

    setState(() => _isSaving = true);
    try {
      final mileage = double.tryParse(_expectedMileageController.text.trim());
      final odo = double.tryParse(_odometerController.text.trim());
      final payload = <String, dynamic>{
        'license_plate': _regController.text.trim().toUpperCase(),
        'make': _manufacturerController.text.trim(),
        if (_modelController.text.trim().isNotEmpty)
          'model': _modelController.text.trim(),
        'year': int.tryParse(_yearController.text.trim()) ?? DateTime.now().year,
        'fuel_type': _fuelType,
        'vehicle_type': _vehicleType,
        'tank_capacity': double.tryParse(_tankController.text.trim()) ?? 400.0,
        'ownership_type': _ownershipType,
        if (mileage != null) 'expected_mileage_kmpl': mileage,
        if (odo != null) 'current_odometer_km': odo,
        if (_chassisController.text.trim().isNotEmpty)
          'chassis_number': _chassisController.text.trim().toUpperCase(),
        if (_engineController.text.trim().isNotEmpty)
          'engine_number': _engineController.text.trim().toUpperCase(),
        if (_insuranceExpiryController.text.trim().isNotEmpty)
          'insurance_expiry': _insuranceExpiryController.text.trim(),
        if (_fitnessExpiryController.text.trim().isNotEmpty)
          'fitness_expiry': _fitnessExpiryController.text.trim(),
        if (_pucExpiryController.text.trim().isNotEmpty)
          'puc_expiry': _pucExpiryController.text.trim(),
        if (_permitExpiryController.text.trim().isNotEmpty)
          'permit_expiry': _permitExpiryController.text.trim(),
        if (_rcStagedUploadId != null && _rcStagedUploadId!.isNotEmpty)
          'rc_staged_upload_id': _rcStagedUploadId,
      };

      await ref.read(fleetRepositoryProvider).addVehicle(payload);
      ref.invalidate(vehiclesProvider);
      if (mounted) {
        Navigator.of(context).pop();
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Vehicle registered cleanly')),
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

  Widget _buildDateField({
    required Key fieldKey,
    required TextEditingController controller,
    required String label,
  }) {
    return TextFormField(
      key: fieldKey,
      controller: controller,
      readOnly: true,
      onTap: () => _pickDate(controller),
      decoration: InputDecoration(
        labelText: label,
        hintText: 'YYYY-MM-DD',
        suffixIcon: controller.text.isNotEmpty
            ? IconButton(
                icon: const Icon(Icons.clear_rounded, size: 18),
                onPressed: () => setState(() => controller.clear()),
              )
            : const Icon(Icons.calendar_today_outlined, size: 18),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final hasStagedRc = _rcStagedUploadId != null && _rcStagedUploadId!.isNotEmpty;

    return Scaffold(
      appBar: AppBar(title: const Text('Add Vehicle')),
      body: Form(
        key: _formKey,
        child: ListView(
          padding: const EdgeInsets.fromLTRB(16, 14, 16, 40),
          children: [
            // 1. Scan / Upload RC (Auto-Fill) Card at top
            VahanCard(
              key: const Key('add_vehicle_scan_rc_card'),
              backgroundColor: hasStagedRc ? AppColors.softGreenTint : null,
              borderColor: hasStagedRc
                  ? AppColors.statusGreen.withValues(alpha: 0.45)
                  : AppColors.primary.withValues(alpha: 0.28),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Container(
                        width: 44,
                        height: 44,
                        decoration: BoxDecoration(
                          color: AppColors.primary.withValues(alpha: 0.12),
                          borderRadius: BorderRadius.circular(12),
                        ),
                        child: _rcLocalBytes != null
                            ? ClipRRect(
                                borderRadius: BorderRadius.circular(12),
                                child: Image.memory(
                                  _rcLocalBytes!,
                                  fit: BoxFit.cover,
                                  errorBuilder: (_, __, ___) => const Icon(
                                    Icons.description_rounded,
                                    color: AppColors.primary,
                                  ),
                                ),
                              )
                            : const Icon(
                                Icons.document_scanner_rounded,
                                color: AppColors.primary,
                              ),
                      ),
                      const SizedBox(width: 12),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            const Text(
                              'Scan / Upload RC (Auto-Fill)',
                              style: TextStyle(
                                fontWeight: FontWeight.w800,
                                fontSize: 15,
                              ),
                            ),
                            const SizedBox(height: 2),
                            Text(
                              hasStagedRc
                                  ? 'Uploaded — will auto-save with vehicle'
                                  : 'Auto-fills plate, make, model, fuel, chassis & engine',
                              key: hasStagedRc
                                  ? const Key('add_vehicle_rc_uploaded_badge')
                                  : null,
                              style: TextStyle(
                                fontSize: 12,
                                fontWeight: hasStagedRc ? FontWeight.w700 : FontWeight.w500,
                                color: hasStagedRc
                                    ? AppColors.statusGreen
                                    : AppColors.coolGray,
                              ),
                            ),
                          ],
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 12),
                  if (_isScanning)
                    const LinearProgressIndicator()
                  else
                    Row(
                      children: [
                        Expanded(
                          child: ElevatedButton.icon(
                            key: const Key('add_vehicle_rc_camera_btn'),
                            onPressed: () => _processImage(ImageSource.camera),
                            icon: const Icon(Icons.camera_alt_outlined, size: 18),
                            label: const Text('Camera'),
                          ),
                        ),
                        const SizedBox(width: 10),
                        Expanded(
                          child: OutlinedButton.icon(
                            key: const Key('add_vehicle_rc_gallery_btn'),
                            onPressed: () => _processImage(ImageSource.gallery),
                            icon: const Icon(Icons.photo_library_outlined, size: 18),
                            label: const Text('Gallery'),
                          ),
                        ),
                      ],
                    ),
                ],
              ),
            ),
            const SizedBox(height: 14),

            // 2. Core Vehicle Identity
            VahanCard(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  TextFormField(
                    controller: _regController,
                    textCapitalization: TextCapitalization.characters,
                    decoration: const InputDecoration(
                      labelText: 'Registration Number *',
                      hintText: 'e.g., MH12AB1234',
                    ),
                    validator: (v) => (v == null || v.trim().length < 4)
                        ? 'Valid registration number required'
                        : null,
                  ),
                  const SizedBox(height: 12),
                  TextFormField(
                    controller: _manufacturerController,
                    decoration: const InputDecoration(
                      labelText: 'Make / Manufacturer *',
                      hintText: 'e.g., Tata Motors',
                    ),
                    validator: (v) => (v == null || v.trim().isEmpty)
                        ? 'Manufacturer required'
                        : null,
                  ),
                  const SizedBox(height: 12),
                  TextFormField(
                    controller: _modelController,
                    decoration: const InputDecoration(
                      labelText: 'Model',
                      hintText: 'e.g., Prima 5530.S',
                    ),
                  ),
                  const SizedBox(height: 12),
                  Row(
                    children: [
                      Expanded(
                        child: TextFormField(
                          controller: _yearController,
                          keyboardType: TextInputType.number,
                          decoration: const InputDecoration(labelText: 'Model Year'),
                        ),
                      ),
                      const SizedBox(width: 10),
                      Expanded(
                        child: TextFormField(
                          controller: _tankController,
                          keyboardType: TextInputType.number,
                          decoration: const InputDecoration(labelText: 'Tank Cap (L)'),
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 12),
                  Row(
                    children: [
                      Expanded(
                        child: DropdownButtonFormField<String>(
                          value: _fuelType,
                          isExpanded: true,
                          decoration: const InputDecoration(labelText: 'Fuel Type'),
                          items: _fuelOptions
                              .map((f) => DropdownMenuItem(value: f, child: Text(f)))
                              .toList(),
                          onChanged: (v) =>
                              setState(() => _fuelType = v ?? 'DIESEL'),
                        ),
                      ),
                      const SizedBox(width: 10),
                      Expanded(
                        child: DropdownButtonFormField<String>(
                          value: _vehicleType,
                          isExpanded: true,
                          decoration:
                              const InputDecoration(labelText: 'Category'),
                          items: [
                            'HEAVY_TRUCK',
                            'MEDIUM_DUTY',
                            'LIGHT_COMMERCIAL',
                            'TRAILER',
                            'TANKER',
                          ]
                              .map((t) => DropdownMenuItem(
                                    value: t,
                                    child: Text(
                                      t.replaceAll('_', ' '),
                                      overflow: TextOverflow.ellipsis,
                                    ),
                                  ))
                              .toList(),
                          onChanged: (v) =>
                              setState(() => _vehicleType = v ?? 'HEAVY_TRUCK'),
                        ),
                      ),
                    ],
                  ),
                ],
              ),
            ),
            const SizedBox(height: 14),

            // 3. Operational Baselines Section
            VahanCard(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Text(
                    'Operational Baselines',
                    style: TextStyle(fontWeight: FontWeight.w800, fontSize: 15),
                  ),
                  const SizedBox(height: 12),
                  Row(
                    children: [
                      Expanded(
                        child: TextFormField(
                          key: const Key('add_vehicle_expected_mileage_field'),
                          controller: _expectedMileageController,
                          keyboardType:
                              const TextInputType.numberWithOptions(decimal: true),
                          decoration: const InputDecoration(
                            labelText: 'Expected Mileage (km/L)',
                            hintText: 'e.g., 4.5',
                          ),
                        ),
                      ),
                      const SizedBox(width: 10),
                      Expanded(
                        child: TextFormField(
                          key: const Key('add_vehicle_odometer_field'),
                          controller: _odometerController,
                          keyboardType:
                              const TextInputType.numberWithOptions(decimal: true),
                          decoration: const InputDecoration(
                            labelText: 'Current Odometer (km)',
                            hintText: 'e.g., 48200',
                          ),
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 14),
                  const Text(
                    'Ownership Type',
                    style: TextStyle(fontWeight: FontWeight.w700, fontSize: 13),
                  ),
                  const SizedBox(height: 8),
                  Row(
                    children: [
                      Expanded(
                        child: ChoiceChip(
                          key: const Key('add_vehicle_ownership_owned'),
                          label: const SizedBox(
                            width: double.infinity,
                            child: Text('Owned', textAlign: TextAlign.center),
                          ),
                          selected: _ownershipType == 'OWNED',
                          selectedColor: AppColors.mutedGreen,
                          onSelected: (_) =>
                              setState(() => _ownershipType = 'OWNED'),
                        ),
                      ),
                      const SizedBox(width: 10),
                      Expanded(
                        child: ChoiceChip(
                          key: const Key('add_vehicle_ownership_attached'),
                          label: const SizedBox(
                            width: double.infinity,
                            child: Text(
                              'Attached / Market',
                              textAlign: TextAlign.center,
                            ),
                          ),
                          selected: _ownershipType == 'ATTACHED',
                          selectedColor: AppColors.mutedGreen,
                          onSelected: (_) =>
                              setState(() => _ownershipType = 'ATTACHED'),
                        ),
                      ),
                    ],
                  ),
                ],
              ),
            ),
            const SizedBox(height: 14),

            // 4. Collapsible Compliance & RC Technical Section
            VahanCard(
              padding: EdgeInsets.zero,
              child: ExpansionTile(
                key: const Key('add_vehicle_compliance_tile'),
                leading: const Icon(
                  Icons.verified_user_outlined,
                  color: AppColors.primary,
                ),
                title: const Text(
                  'Compliance & Expiry Dates (Optional)',
                  style: TextStyle(fontWeight: FontWeight.w700, fontSize: 14),
                ),
                subtitle: const Text(
                  'Insurance, Fitness (FC), PUC, Permit & RC Chassis/Engine',
                  style: TextStyle(fontSize: 12),
                ),
                childrenPadding: const EdgeInsets.fromLTRB(16, 4, 16, 16),
                children: [
                  _buildDateField(
                    fieldKey: const Key('add_vehicle_insurance_expiry_field'),
                    controller: _insuranceExpiryController,
                    label: 'Insurance Expiry',
                  ),
                  const SizedBox(height: 10),
                  _buildDateField(
                    fieldKey: const Key('add_vehicle_fitness_expiry_field'),
                    controller: _fitnessExpiryController,
                    label: 'Fitness (FC) Expiry',
                  ),
                  const SizedBox(height: 10),
                  _buildDateField(
                    fieldKey: const Key('add_vehicle_puc_expiry_field'),
                    controller: _pucExpiryController,
                    label: 'PUC Expiry',
                  ),
                  const SizedBox(height: 10),
                  _buildDateField(
                    fieldKey: const Key('add_vehicle_permit_expiry_field'),
                    controller: _permitExpiryController,
                    label: 'Permit Expiry',
                  ),
                  const SizedBox(height: 12),
                  TextFormField(
                    key: const Key('add_vehicle_chassis_field'),
                    controller: _chassisController,
                    textCapitalization: TextCapitalization.characters,
                    decoration: const InputDecoration(
                      labelText: 'Chassis Number (Optional)',
                    ),
                  ),
                  const SizedBox(height: 10),
                  TextFormField(
                    key: const Key('add_vehicle_engine_field'),
                    controller: _engineController,
                    textCapitalization: TextCapitalization.characters,
                    decoration: const InputDecoration(
                      labelText: 'Engine Number (Optional)',
                    ),
                  ),
                ],
              ),
            ),
            const SizedBox(height: 20),

            ElevatedButton(
              key: const Key('add_vehicle_submit_button'),
              onPressed: _isSaving ? null : _submitTruck,
              child: _isSaving
                  ? const SizedBox(
                      width: 20,
                      height: 20,
                      child: CircularProgressIndicator(
                        strokeWidth: 2,
                        color: Colors.white,
                      ),
                    )
                  : const Text('Save Vehicle to Fleet'),
            ),
          ],
        ),
      ),
    );
  }
}
