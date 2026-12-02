import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../../core/config/theme/app_colors.dart';
import '../../../../core/widgets/vahan_widgets.dart';
import '../../../dashboard/presentation/providers/dashboard_providers.dart';

class VehicleDetailScreen extends ConsumerWidget {
  const VehicleDetailScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final vehicleAsync = ref.watch(assignedVehicleProvider);

    return Scaffold(
      appBar: VahanAppHeader(
        title: 'Assigned Vehicle',
        showBack: true,
        actions: [
          IconButton(
            icon: const Icon(Icons.refresh_rounded),
            onPressed: () => ref.invalidate(assignedVehicleProvider),
          ),
        ],
      ),
      body: vehicleAsync.when(
        loading: () => const LoadingState(message: 'Loading vehicle specifications...'),
        error: (err, _) => ErrorState(
          message: err.toString().replaceFirst('Exception: ', ''),
          onRetry: () => ref.invalidate(assignedVehicleProvider),
        ),
        data: (vehicleData) {
          final registration = vehicleData['registration_number']?.toString() ?? 'Assigned Truck';
          final make = vehicleData['make']?.toString() ?? vehicleData['brand']?.toString() ?? '';
          final model = vehicleData['model']?.toString() ?? '';
          final vin = vehicleData['vin']?.toString() ?? 'N/A';
          final year = vehicleData['year']?.toString() ?? 'N/A';
          final fuelType = vehicleData['fuel_type']?.toString() ?? 'Diesel';
          final odometer = vehicleData['current_odometer'] ?? vehicleData['odometer'];

          final insuranceStatus = (vehicleData['insurance_status'] ?? 'UNVERIFIED').toString();
          final fitnessStatus = (vehicleData['fitness_status'] ?? 'UNVERIFIED').toString();
          final pucStatus = (vehicleData['puc_status'] ?? 'UNVERIFIED').toString();
          final permitStatus = (vehicleData['permit_status'] ?? 'UNVERIFIED').toString();

          return ListView(
            padding: const EdgeInsets.fromLTRB(16, 12, 16, 28),
            children: [
              InformationCard(
                gradient: AppColors.heroCardGradient,
                margin: const EdgeInsets.only(bottom: 14),
                child: Row(
                  children: [
                    Container(
                      padding: const EdgeInsets.all(14),
                      decoration: BoxDecoration(
                        color: Colors.white.withValues(alpha: 0.18),
                        borderRadius: BorderRadius.circular(16),
                      ),
                      child: const Icon(Icons.local_shipping_rounded, color: Colors.white, size: 42),
                    ),
                    const SizedBox(width: 14),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            registration,
                            style: const TextStyle(color: Colors.white, fontWeight: FontWeight.w800, fontSize: 21),
                          ),
                          const SizedBox(height: 4),
                          Text(
                            '$make $model'.trim().isNotEmpty ? '$make $model'.trim() : 'Commercial Fleet Vehicle',
                            style: TextStyle(color: Colors.white.withValues(alpha: 0.86), fontSize: 13.5),
                          ),
                          const SizedBox(height: 6),
                          Text(
                            'Year: $year • Fuel: $fuelType',
                            style: TextStyle(color: Colors.white.withValues(alpha: 0.78), fontSize: 12),
                          ),
                        ],
                      ),
                    ),
                  ],
                ),
              ),
              InformationCard(
                margin: const EdgeInsets.only(bottom: 14),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Text('Technical Details', style: TextStyle(fontWeight: FontWeight.w700, fontSize: 15)),
                    const SizedBox(height: 10),
                    _SpecRow(label: 'VIN / Chassis', value: vin),
                    const SizedBox(height: 6),
                    _SpecRow(label: 'Fuel Type', value: fuelType),
                    if (odometer != null) ...[
                      const SizedBox(height: 6),
                      _SpecRow(label: 'Current Odometer', value: '$odometer km'),
                    ],
                  ],
                ),
              ),
              const Text('Compliance Certificates', style: TextStyle(fontSize: 16, fontWeight: FontWeight.w800, color: AppColors.ink)),
              const SizedBox(height: 10),
              _ComplianceCard(title: 'Insurance Policy', status: insuranceStatus),
              _ComplianceCard(title: 'Fitness Certificate', status: fitnessStatus),
              _ComplianceCard(title: 'PUC Certificate', status: pucStatus),
              _ComplianceCard(title: 'National Permit', status: permitStatus),
              const SizedBox(height: 14),
              Row(
                children: [
                  Expanded(
                    child: PrimaryButton(
                      label: 'Pre-Trip Inspection',
                      icon: Icons.fact_check_outlined,
                      onPressed: () => context.push('/inspection', extra: {'type': 'PRE_TRIP'}),
                    ),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: SecondaryButton(
                      label: 'Report Breakdown',
                      icon: Icons.build_circle_outlined,
                      color: AppColors.error,
                      onPressed: () => context.push('/emergency'),
                    ),
                  ),
                ],
              ),
            ],
          );
        },
      ),
    );
  }
}

class _SpecRow extends StatelessWidget {
  const _SpecRow({required this.label, required this.value});
  final String label;
  final String value;

  @override
  Widget build(BuildContext context) {
    return Row(
      children: [
        Expanded(child: Text(label, style: const TextStyle(color: AppColors.coolGray, fontSize: 13))),
        Text(value, style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 13.5, color: AppColors.ink)),
      ],
    );
  }
}

class _ComplianceCard extends StatelessWidget {
  const _ComplianceCard({required this.title, required this.status});
  final String title;
  final String status;

  @override
  Widget build(BuildContext context) {
    return InformationCard(
      margin: const EdgeInsets.only(bottom: 10),
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
      child: Row(
        children: [
          const Icon(Icons.verified_outlined, color: AppColors.primaryDark, size: 22),
          const SizedBox(width: 12),
          Expanded(child: Text(title, style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 14))),
          StatusBadge.fromStatus(status, compact: true),
        ],
      ),
    );
  }
}
