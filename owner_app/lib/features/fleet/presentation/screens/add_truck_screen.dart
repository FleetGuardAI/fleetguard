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

  String _fuelType = 'DIESEL';
  String _vehicleType = 'HEAVY_TRUCK';
  bool _isScanning = false;
  bool _isSaving = false;
  bool _showForm = false;

  @override
  void dispose() {
    _regController.dispose();
    _manufacturerController.dispose();
    _modelController.dispose();
    _yearController.dispose();
    _tankController.dispose();
    super.dispose();
  }

  Future<void> _processImage(ImageSource source) async {
    final picker = ImagePicker();
    final pickedFile = await picker.pickImage(source: source, imageQuality: 85);
    if (pickedFile == null) return;

    setState(() => _isScanning = true);
    try {
      final data =
          await ref.read(fleetRepositoryProvider).uploadRCForOCR(pickedFile.path);
      if (!mounted) return;
      _regController.text =
          data['registration_number']?.toString() ?? data['license_plate']?.toString() ?? '';
      _manufacturerController.text =
          data['maker']?.toString() ?? data['make']?.toString() ?? '';
      _modelController.text = data['model']?.toString() ?? '';
      if (data['fuel_type'] != null) {
        _fuelType = data['fuel_type'].toString().toUpperCase();
      }
      setState(() => _showForm = true);
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text('RC Scan failed: ${ApiException.fromDio(e).message}. You can enter manually.'),
            backgroundColor: AppColors.warning,
          ),
        );
        setState(() => _showForm = true);
      }
    } finally {
      if (mounted) setState(() => _isScanning = false);
    }
  }

  Future<void> _submitTruck() async {
    if (!(_formKey.currentState?.validate() ?? false)) return;
    if (_isSaving) return;

    setState(() => _isSaving = true);
    try {
      await ref.read(fleetRepositoryProvider).addVehicle({
        'license_plate': _regController.text.trim().toUpperCase(),
        'make': _manufacturerController.text.trim(),
        if (_modelController.text.trim().isNotEmpty)
          'model': _modelController.text.trim(),
        'year': int.tryParse(_yearController.text.trim()) ?? DateTime.now().year,
        'fuel_type': _fuelType,
        'vehicle_type': _vehicleType,
        'tank_capacity': double.tryParse(_tankController.text.trim()) ?? 400.0,
      });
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

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Add Vehicle')),
      body: _showForm
          ? Form(
              key: _formKey,
              child: ListView(
                padding: const EdgeInsets.all(16),
                children: [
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
                                decoration:
                                    const InputDecoration(labelText: 'Model Year'),
                              ),
                            ),
                            const SizedBox(width: 10),
                            Expanded(
                              child: TextFormField(
                                controller: _tankController,
                                keyboardType: TextInputType.number,
                                decoration: const InputDecoration(
                                    labelText: 'Tank Cap (L)'),
                              ),
                            ),
                          ],
                        ),
                        const SizedBox(height: 12),
                        DropdownButtonFormField<String>(
                          value: _fuelType,
                          decoration: const InputDecoration(labelText: 'Fuel Type'),
                          items: ['DIESEL', 'PETROL', 'CNG', 'ELECTRIC']
                              .map((f) => DropdownMenuItem(value: f, child: Text(f)))
                              .toList(),
                          onChanged: (v) =>
                              setState(() => _fuelType = v ?? 'DIESEL'),
                        ),
                        const SizedBox(height: 12),
                        DropdownButtonFormField<String>(
                          value: _vehicleType,
                          decoration:
                              const InputDecoration(labelText: 'Vehicle Category'),
                          items: ['HEAVY_TRUCK', 'MEDIUM_DUTY', 'LIGHT_COMMERCIAL', 'TRAILER', 'TANKER']
                              .map((t) => DropdownMenuItem(
                                    value: t,
                                    child: Text(t.replaceAll('_', ' ')),
                                  ))
                              .toList(),
                          onChanged: (v) =>
                              setState(() => _vehicleType = v ?? 'HEAVY_TRUCK'),
                        ),
                        const SizedBox(height: 20),
                        ElevatedButton(
                          onPressed: _isSaving ? null : _submitTruck,
                          child: _isSaving
                              ? const SizedBox(
                                  width: 20,
                                  height: 20,
                                  child: CircularProgressIndicator(
                                      strokeWidth: 2, color: Colors.white),
                                )
                              : const Text('Save Vehicle to Fleet'),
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
                      label: const Text('Scan Registration Certificate (RC)'),
                    ),
                    const SizedBox(height: 12),
                    OutlinedButton.icon(
                      onPressed: _isScanning
                          ? null
                          : () => _processImage(ImageSource.gallery),
                      icon: const Icon(Icons.photo_library_outlined),
                      label: const Text('Upload RC from Gallery'),
                    ),
                    const SizedBox(height: 12),
                    TextButton.icon(
                      onPressed: () => setState(() => _showForm = true),
                      icon: const Icon(Icons.edit_note_rounded),
                      label: const Text('Enter Vehicle Details Manually'),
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
