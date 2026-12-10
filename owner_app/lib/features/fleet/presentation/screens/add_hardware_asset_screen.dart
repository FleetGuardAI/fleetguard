import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import '../../../../core/network/api_client.dart';
import '../../../../core/theme/app_colors.dart';
import '../../../../core/widgets/vahan_components.dart';
import '../../data/fleet_repository.dart';
import '../providers/fleet_provider.dart';

class AddHardwareAssetScreen extends ConsumerStatefulWidget {
  const AddHardwareAssetScreen({super.key});

  @override
  ConsumerState<AddHardwareAssetScreen> createState() =>
      _AddHardwareAssetScreenState();
}

class _AddHardwareAssetScreenState
    extends ConsumerState<AddHardwareAssetScreen> {
  final _formKey = GlobalKey<FormState>();
  final _apiKeyController = TextEditingController();
  final _deviceNameController = TextEditingController();

  bool _obscureApiKey = true;
  bool _isLoading = false;
  int? _selectedVehicleId;

  @override
  void dispose() {
    _apiKeyController.dispose();
    _deviceNameController.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    if (!(_formKey.currentState?.validate() ?? false)) return;
    if (_selectedVehicleId == null) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Please select a vehicle to link')),
      );
      return;
    }

    setState(() => _isLoading = true);
    try {
      await ref.read(fleetRepositoryProvider).registerHardwareAsset({
        'api_key': _apiKeyController.text.trim(),
        'vehicle_id': _selectedVehicleId,
        'device_name': _deviceNameController.text.trim(),
      });
      ref.invalidate(hardwareAssetsProvider);
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Hardware asset linked cleanly')),
        );
        context.pop();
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
      if (mounted) setState(() => _isLoading = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final vehiclesAsync = ref.watch(vehiclesProvider);

    return Scaffold(
      appBar: AppBar(title: const Text('Register GPS Hardware')),
      body: Form(
        key: _formKey,
        child: ListView(
          padding: const EdgeInsets.all(16),
          children: [
            VahanCard(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  TextFormField(
                    controller: _deviceNameController,
                    decoration: const InputDecoration(
                      labelText: 'Device Name / Model *',
                      hintText: 'e.g., Teltonika FMB920 - Unit 4',
                    ),
                    validator: (v) => (v == null || v.trim().isEmpty)
                        ? 'Device name required'
                        : null,
                  ),
                  const SizedBox(height: 12),
                  TextFormField(
                    controller: _apiKeyController,
                    obscureText: _obscureApiKey,
                    decoration: InputDecoration(
                      labelText: 'Device API Key / Token *',
                      suffixIcon: IconButton(
                        icon: Icon(
                          _obscureApiKey
                              ? Icons.visibility_outlined
                              : Icons.visibility_off_outlined,
                        ),
                        onPressed: () =>
                            setState(() => _obscureApiKey = !_obscureApiKey),
                      ),
                    ),
                    validator: (v) => (v == null || v.trim().isEmpty)
                        ? 'API Key / IMEI required'
                        : null,
                  ),
                  const SizedBox(height: 12),
                  vehiclesAsync.when(
                    loading: () => const LinearProgressIndicator(),
                    error: (e, _) => Text('Error loading vehicles: $e'),
                    data: (vehicles) => DropdownButtonFormField<int>(
                      value: _selectedVehicleId,
                      decoration:
                          const InputDecoration(labelText: 'Target Vehicle *'),
                      items: vehicles
                          .map((v) => DropdownMenuItem(
                                value: v.id,
                                child: Text('${v.licensePlate} (${v.make})'),
                              ))
                          .toList(),
                      onChanged: (v) => setState(() => _selectedVehicleId = v),
                      validator: (v) => v == null ? 'Select a vehicle' : null,
                    ),
                  ),
                  const SizedBox(height: 20),
                  ElevatedButton(
                    onPressed: _isLoading ? null : _submit,
                    child: _isLoading
                        ? const SizedBox(
                            width: 20,
                            height: 20,
                            child: CircularProgressIndicator(
                                strokeWidth: 2, color: Colors.white),
                          )
                        : const Text('Register & Link Device'),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}
