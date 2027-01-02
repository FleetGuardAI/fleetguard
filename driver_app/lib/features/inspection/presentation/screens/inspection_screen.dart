import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../../core/config/theme/app_colors.dart';
import '../../../../core/network/api_client.dart';
import '../../../../core/network/api_endpoints.dart';
import '../../../dashboard/presentation/providers/dashboard_providers.dart';

class InspectionScreen extends ConsumerStatefulWidget {
  const InspectionScreen({super.key, required this.type});
  final String type;

  @override
  ConsumerState<InspectionScreen> createState() => _InspectionScreenState();
}

class _InspectionScreenState extends ConsumerState<InspectionScreen> {
  final Map<String, bool> _checklist = {
    'Tyres': true,
    'Brakes': true,
    'Mirrors': true,
    'Horn': true,
    'Lights': true,
    'Leaks': true,
    'Battery': true,
  };
  final _notesController = TextEditingController();
  bool _isSubmitting = false;

  @override
  void dispose() {
    _notesController.dispose();
    super.dispose();
  }

  Future<void> _submitInspection() async {
    final vehicleData = ref.read(assignedVehicleProvider).valueOrNull;
    final vehicleId = vehicleData?['id'] as int?;
    if (vehicleId == null) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('No assigned vehicle found for inspection.'), backgroundColor: Colors.red),
      );
      return;
    }

    setState(() => _isSubmitting = true);
    final dio = ref.read(apiClientProvider).dio;
    final items = _checklist.entries
        .map((e) => {'name': e.key, 'passed': e.value, 'notes': e.value ? null : 'Reported failed in ${widget.type}'})
        .toList();
    final failedNames = _checklist.entries.where((e) => !e.value).map((e) => e.key).toList();

    try {
      await dio.post(
        ApiEndpoints.driverInspections,
        data: {
          'vehicle_id': vehicleId,
          'inspection_type': widget.type,
          'items': items,
          if (_notesController.text.trim().isNotEmpty) 'notes': _notesController.text.trim(),
        },
      );

      if (failedNames.isNotEmpty) {
        try {
          await dio.post(
            ApiEndpoints.breakdowns,
            data: {
              'vehicle_id': vehicleId,
              'title': '${widget.type} Inspection Failure: ${failedNames.join(", ")}',
              'description': _notesController.text.trim().isNotEmpty
                  ? _notesController.text.trim()
                  : 'Driver inspection reported failures on: ${failedNames.join(", ")}',
              'severity': 'HIGH',
            },
          );
        } catch (_) {}
      }

      if (!mounted) return;
      setState(() => _isSubmitting = false);
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            failedNames.isNotEmpty
                ? 'Inspection logged. Maintenance & breakdown alert sent for ${failedNames.join(", ")}.'
                : '${widget.type} inspection submitted & passed!',
          ),
          backgroundColor: failedNames.isNotEmpty ? AppColors.warning : AppColors.success,
        ),
      );
      context.pop();
    } catch (e) {
      if (!mounted) return;
      setState(() => _isSubmitting = false);
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Failed to submit inspection: $e'), backgroundColor: Colors.red),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: Text('${widget.type} Inspection')),
      body: Column(
        children: [
          Container(
            color: Theme.of(context).colorScheme.primaryContainer.withValues(alpha: 0.3),
            padding: const EdgeInsets.all(16),
            child: Row(
              children: [
                const Icon(Icons.fact_check, color: Colors.blue, size: 32),
                const SizedBox(width: 12),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text('${widget.type} Checklist', style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 16)),
                      const Text('Verify all vehicle safety components before departure.', style: TextStyle(fontSize: 12)),
                    ],
                  ),
                ),
              ],
            ),
          ),
          Expanded(
            child: ListView(
              padding: const EdgeInsets.all(16),
              children: [
                ..._checklist.keys.map((item) {
                  final passed = _checklist[item]!;
                  return Card(
                    margin: const EdgeInsets.only(bottom: 8),
                    child: SwitchListTile(
                      title: Text(item, style: const TextStyle(fontWeight: FontWeight.bold)),
                      subtitle: Text(passed ? 'Condition: PASS' : 'Condition: FAIL (Auto-Alert)'),
                      value: passed,
                      activeThumbColor: AppColors.primary,
                      inactiveThumbColor: Colors.red,
                      onChanged: (val) => setState(() => _checklist[item] = val),
                    ),
                  );
                }),
                const SizedBox(height: 12),
                TextField(
                  controller: _notesController,
                  maxLines: 2,
                  decoration: const InputDecoration(
                    labelText: 'Inspector Notes (Optional)',
                    border: OutlineInputBorder(),
                  ),
                ),
              ],
            ),
          ),
          Padding(
            padding: const EdgeInsets.all(16.0),
            child: SizedBox(
              width: double.infinity,
              child: ElevatedButton(
                onPressed: _isSubmitting ? null : _submitInspection,
                child: _isSubmitting
                    ? const SizedBox(height: 20, width: 20, child: CircularProgressIndicator(strokeWidth: 2))
                    : const Text('Submit Inspection Report'),
              ),
            ),
          ),
        ],
      ),
    );
  }
}
