import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:fleetguard_driver/features/dashboard/presentation/providers/dashboard_providers.dart';

class VehicleDetailScreen extends ConsumerWidget {
  const VehicleDetailScreen({super.key});

  Color _statusColor(String status) {
    final s = status.toUpperCase();
    if (s == 'VALID' || s == 'NON_EXPIRING' || s == 'ACTIVE') return Colors.green;
    if (s == 'EXPIRING_SOON' || s == 'PENDING_VERIFICATION') return Colors.orange;
    if (s == 'EXPIRED' || s == 'MISSING' || s == 'REJECTED') return Colors.red;
    return Colors.grey;
  }

  IconData _statusIcon(String status) {
    final s = status.toUpperCase();
    if (s == 'VALID' || s == 'NON_EXPIRING' || s == 'ACTIVE') return Icons.verified;
    if (s == 'EXPIRING_SOON' || s == 'PENDING_VERIFICATION') return Icons.warning_amber;
    if (s == 'EXPIRED' || s == 'MISSING' || s == 'REJECTED') return Icons.error_outline;
    return Icons.help_outline;
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final vehicleAsync = ref.watch(assignedVehicleProvider);

    return Scaffold(
      appBar: AppBar(title: const Text('Assigned Vehicle Details')),
      body: vehicleAsync.when(
        loading: () => const Center(child: CircularProgressIndicator()),
        error: (err, stack) => Center(child: Text('Error loading vehicle: $err')),
        data: (vehicleData) {
          final registration = vehicleData['registration_number'] ?? 'Unknown Registration';
          final make = vehicleData['make'] ?? vehicleData['brand'] ?? 'Unknown Make';
          final model = vehicleData['model'] ?? 'Unknown Model';
          final vin = vehicleData['vin'] ?? 'Unknown VIN';
          final year = vehicleData['year'] ?? 'Unknown Year';

          final insuranceStatus = (vehicleData['insurance_status'] ?? 'UNVERIFIED').toString();
          final fitnessStatus = (vehicleData['fitness_status'] ?? 'UNVERIFIED').toString();
          final pucStatus = (vehicleData['puc_status'] ?? 'UNVERIFIED').toString();
          final permitStatus = (vehicleData['permit_status'] ?? 'UNVERIFIED').toString();

          return SingleChildScrollView(
            padding: const EdgeInsets.all(24.0),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Card(
                  child: Column(
                    children: [
                      Container(
                        height: 160,
                        width: double.infinity,
                        decoration: BoxDecoration(
                          color: Theme.of(context).colorScheme.primaryContainer,
                          borderRadius: const BorderRadius.vertical(top: Radius.circular(16)),
                        ),
                        child: Column(
                          mainAxisAlignment: MainAxisAlignment.center,
                          children: [
                            const Icon(Icons.local_shipping, size: 70, color: Colors.white),
                            const SizedBox(height: 8),
                            Text(registration.toString(), style: const TextStyle(color: Colors.white, fontWeight: FontWeight.bold, fontSize: 22)),
                          ],
                        ),
                      ),
                      Padding(
                        padding: const EdgeInsets.all(16.0),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text('$make $model', style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 16)),
                            const SizedBox(height: 4),
                            Text('VIN: $vin • Year: $year'),
                          ],
                        ),
                      ),
                    ],
                  ),
                ),
                const SizedBox(height: 20),
                Text('Compliance & Documents', style: Theme.of(context).textTheme.titleLarge?.copyWith(fontWeight: FontWeight.bold)),
                const SizedBox(height: 12),
                _buildComplianceRow('Insurance Policy', insuranceStatus),
                _buildComplianceRow('Fitness Certificate', fitnessStatus),
                _buildComplianceRow('PUC Certificate', pucStatus),
                _buildComplianceRow('National Permit', permitStatus),
                const SizedBox(height: 20),
                Card(
                  child: ListTile(
                    leading: const CircleAvatar(child: Icon(Icons.person)),
                    title: const Text('Assigned Dispatcher', style: TextStyle(fontWeight: FontWeight.bold)),
                    subtitle: Text('${vehicleData['assigned_dispatcher'] ?? 'Fleet Operations Center'}\nContact via Support'),
                  ),
                ),
              ],
            ),
          );
        },
      ),
    );
  }

  Widget _buildComplianceRow(String label, String status) {
    final color = _statusColor(status);
    final icon = _statusIcon(status);
    return Card(
      margin: const EdgeInsets.only(bottom: 8),
      child: ListTile(
        title: Text(label, style: const TextStyle(fontWeight: FontWeight.bold)),
        subtitle: Text(
          status.replaceAll('_', ' '),
          style: TextStyle(color: color, fontWeight: FontWeight.w600),
        ),
        trailing: Icon(icon, color: color),
      ),
    );
  }
}
