import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../../core/config/theme/app_colors.dart';
import '../../../../core/widgets/vahan_widgets.dart';
import '../../../../l10n/driver_strings.dart';
import '../../../../theme/sc1_theme.dart';
import '../../../dashboard/presentation/providers/dashboard_providers.dart';

class VehicleDetailScreen extends ConsumerWidget {
  const VehicleDetailScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final vehicleAsync = ref.watch(assignedVehicleProvider);
    final isHi = ref.watch(driverLocaleProvider) == DriverLocale.hi;

    return Scaffold(
      backgroundColor: SC1Colors.warmPaper,
      appBar: AppBar(
        backgroundColor: SC1Colors.graphite,
        foregroundColor: Colors.white,
        automaticallyImplyLeading: false,
        title: Text(
          isHi ? 'मेरा ट्रक' : 'Assigned Vehicle',
          style: SC1Typography.ui(
            fontSize: 18,
            fontWeight: FontWeight.w700,
            color: Colors.white,
          ),
        ),
        actions: [
          IconButton(
            icon: const Icon(Icons.refresh_rounded, color: Colors.white),
            onPressed: () => ref.invalidate(assignedVehicleProvider),
          ),
        ],
      ),
      body: vehicleAsync.when(
        loading: () => const Center(
          child: CircularProgressIndicator(
            strokeWidth: 2.2,
            color: SC1Colors.graphite,
          ),
        ),
        error: (err, _) => ErrorState(
          message: err.toString().replaceFirst('Exception: ', ''),
          onRetry: () => ref.invalidate(assignedVehicleProvider),
        ),
        data: (vehicleData) {
          final rawReg = vehicleData['registration_number']?.toString() ?? '';
          final registration = rawReg.isNotEmpty
              ? formatIndianPlate(rawReg)
              : (isHi ? 'असाइन ट्रक' : 'Assigned Truck');
          final make =
              vehicleData['make']?.toString() ??
              vehicleData['brand']?.toString() ??
              '';
          final model = vehicleData['model']?.toString() ?? '';
          final modelLabel = '$make $model'.trim().isNotEmpty
              ? '$make $model'.trim()
              : (isHi ? 'कमर्शियल ट्रक' : 'Commercial Fleet Vehicle');
          final vin = vehicleData['vin']?.toString() ?? 'N/A';
          final year = vehicleData['year']?.toString() ?? 'N/A';
          final fuelType = vehicleData['fuel_type']?.toString() ?? 'Diesel';
          final odometer =
              vehicleData['current_odometer'] ?? vehicleData['odometer'];

          final insuranceStatus =
              (vehicleData['insurance_status'] ?? 'MISSING').toString();
          final fitnessStatus =
              (vehicleData['fitness_status'] ?? 'MISSING').toString();
          final pucStatus = (vehicleData['puc_status'] ?? 'MISSING').toString();
          final permitStatus =
              (vehicleData['permit_status'] ?? 'MISSING').toString();

          return ListView(
            padding: const EdgeInsets.fromLTRB(16, 16, 16, 28),
            children: [
              // Matte Graphite Hero Card with commercial yellow-strip plate badge
              Container(
                padding: const EdgeInsets.all(16),
                decoration: BoxDecoration(
                  color: SC1Colors.graphite,
                  borderRadius: BorderRadius.circular(16),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        Container(
                          height: 40,
                          decoration: BoxDecoration(
                            color: Colors.white,
                            borderRadius: BorderRadius.circular(8),
                          ),
                          child: ClipRRect(
                            borderRadius: BorderRadius.circular(8),
                            child: Row(
                              mainAxisSize: MainAxisSize.min,
                              children: [
                                Container(
                                  width: 6,
                                  height: double.infinity,
                                  color: SC1Colors.amberPlate,
                                ),
                                Padding(
                                  padding: const EdgeInsets.symmetric(
                                    horizontal: 12,
                                  ),
                                  child: Text(
                                    registration,
                                    style: SC1Typography.mono(
                                      fontSize: 16,
                                      fontWeight: FontWeight.w700,
                                      letterSpacing: 1.0,
                                      color: SC1Colors.textPrimary,
                                    ),
                                  ),
                                ),
                              ],
                            ),
                          ),
                        ),
                        const Spacer(),
                        Container(
                          padding: const EdgeInsets.all(10),
                          decoration: BoxDecoration(
                            color: SC1Colors.graphiteSurface,
                            borderRadius: BorderRadius.circular(10),
                            border: Border.all(color: SC1Colors.graphiteBorder),
                          ),
                          child: const Icon(
                            Icons.local_shipping_outlined,
                            color: Colors.white,
                            size: 24,
                          ),
                        ),
                      ],
                    ),
                    const SizedBox(height: 14),
                    Text(
                      modelLabel,
                      style: SC1Typography.ui(
                        fontSize: 18,
                        fontWeight: FontWeight.w700,
                        color: Colors.white,
                      ),
                    ),
                    const SizedBox(height: 4),
                    Text(
                      '${isHi ? 'मॉडल वर्ष' : 'Year'}: $year • ${isHi ? 'ईंधन' : 'Fuel'}: $fuelType',
                      style: SC1Typography.ui(
                        fontSize: 13,
                        color: SC1Colors.textMutedOnDark,
                      ),
                    ),
                  ],
                ),
              ),

              const SizedBox(height: 14),

              // Technical Details Card
              Container(
                padding: const EdgeInsets.all(16),
                decoration: SC1Theme.cardDecoration,
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      isHi ? 'तकनीकी विवरण' : 'Technical Details',
                      style: SC1Typography.ui(
                        fontSize: 14,
                        fontWeight: FontWeight.w700,
                        color: SC1Colors.textPrimary,
                      ),
                    ),
                    const Padding(
                      padding: EdgeInsets.symmetric(vertical: 10),
                      child: Divider(height: 1, color: SC1Colors.divider),
                    ),
                    _SpecRow(
                      label: isHi ? 'VIN / चेसिस' : 'VIN / Chassis',
                      value: vin,
                      mono: true,
                    ),
                    const SizedBox(height: 8),
                    _SpecRow(
                      label: isHi ? 'ईंधन प्रकार' : 'Fuel Type',
                      value: fuelType,
                    ),
                    if (odometer != null) ...[
                      const SizedBox(height: 8),
                      _SpecRow(
                        label: isHi ? 'ओडोमीटर' : 'Current Odometer',
                        value: odometer is num
                            ? '${formatIndianNumber(odometer)} km'
                            : '$odometer km',
                        mono: true,
                      ),
                    ],
                  ],
                ),
              ),

              const SizedBox(height: 18),

              Text(
                isHi ? 'कागजात और परमिट' : 'Compliance Certificates',
                style: SC1Typography.ui(
                  fontSize: 14,
                  fontWeight: FontWeight.w700,
                  color: SC1Colors.textPrimary,
                ),
              ),
              const SizedBox(height: 10),

              _ComplianceCard(
                title: isHi ? 'बीमा पॉलिसी' : 'Insurance Policy',
                status: insuranceStatus,
              ),
              _ComplianceCard(
                title: isHi ? 'फिटनेस सर्टिफिकेट' : 'Fitness Certificate',
                status: fitnessStatus,
              ),
              _ComplianceCard(
                title: isHi ? 'PUC सर्टिफिकेट' : 'PUC Certificate',
                status: pucStatus,
              ),
              _ComplianceCard(
                title: isHi ? 'नेशनल परमिट' : 'National Permit',
                status: permitStatus,
              ),

              const SizedBox(height: 14),

              // Concise, non-truncating buttons at 360px
              Row(
                children: [
                  Expanded(
                    child: SizedBox(
                      height: 48,
                      child: ElevatedButton.icon(
                        style: ElevatedButton.styleFrom(
                          backgroundColor: SC1Colors.graphite,
                          foregroundColor: Colors.white,
                          elevation: 0,
                          padding: const EdgeInsets.symmetric(horizontal: 10),
                          shape: RoundedRectangleBorder(
                            borderRadius: BorderRadius.circular(10),
                          ),
                        ),
                        onPressed: () => context.push(
                          '/inspection',
                          extra: {'type': 'PRE_TRIP'},
                        ),
                        icon: const Icon(Icons.fact_check_outlined, size: 18),
                        label: FittedBox(
                          fit: BoxFit.scaleDown,
                          child: Text(
                            isHi ? 'प्री-ट्रिप जांच' : 'Pre-Trip Check',
                            maxLines: 1,
                            style: SC1Typography.ui(
                              fontSize: 13.5,
                              fontWeight: FontWeight.w600,
                              color: Colors.white,
                            ),
                          ),
                        ),
                      ),
                    ),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: SizedBox(
                      height: 48,
                      child: OutlinedButton.icon(
                        style: OutlinedButton.styleFrom(
                          backgroundColor: AppColors.errorBg,
                          foregroundColor: AppColors.error,
                          padding: const EdgeInsets.symmetric(horizontal: 10),
                          side: const BorderSide(
                            color: Color(0xFFEACFCF),
                            width: 1,
                          ),
                          shape: RoundedRectangleBorder(
                            borderRadius: BorderRadius.circular(10),
                          ),
                        ),
                        onPressed: () => context.push('/emergency'),
                        icon: const Icon(Icons.build_circle_outlined, size: 18),
                        label: FittedBox(
                          fit: BoxFit.scaleDown,
                          child: Text(
                            isHi ? 'ब्रेकडाउन' : 'Breakdown',
                            maxLines: 1,
                            style: SC1Typography.ui(
                              fontSize: 13.5,
                              fontWeight: FontWeight.w600,
                              color: AppColors.error,
                            ),
                          ),
                        ),
                      ),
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
  const _SpecRow({
    required this.label,
    required this.value,
    this.mono = false,
  });

  final String label;
  final String value;
  final bool mono;

  @override
  Widget build(BuildContext context) {
    return Row(
      children: [
        Expanded(
          child: Text(
            label,
            style: SC1Typography.ui(
              fontSize: 13,
              color: SC1Colors.textMuted,
            ),
          ),
        ),
        Text(
          value,
          style: mono
              ? SC1Typography.mono(
                  fontSize: 13,
                  fontWeight: FontWeight.w600,
                  color: SC1Colors.textPrimary,
                )
              : SC1Typography.ui(
                  fontSize: 13.5,
                  fontWeight: FontWeight.w600,
                  color: SC1Colors.textPrimary,
                ),
        ),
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
    final upper = status.trim().toUpperCase();
    final isValid = upper == 'VALID' || upper == 'VERIFIED' || upper == 'ACTIVE';
    final isError = upper == 'EXPIRED' || upper == 'REJECTED';

    final iconColor = isValid
        ? AppColors.success
        : (isError ? AppColors.error : AppColors.warning);
    final iconData = isValid
        ? Icons.check_circle_outline_rounded
        : (isError ? Icons.error_outline_rounded : Icons.warning_amber_rounded);

    return Container(
      margin: const EdgeInsets.only(bottom: 10),
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
      decoration: SC1Theme.cardDecoration,
      child: Row(
        children: [
          Icon(iconData, color: iconColor, size: 20),
          const SizedBox(width: 10),
          Expanded(
            child: Text(
              title,
              style: SC1Typography.ui(
                fontSize: 13.5,
                fontWeight: FontWeight.w600,
                color: SC1Colors.textPrimary,
              ),
            ),
          ),
          StatusBadge.fromStatus(status, compact: true),
        ],
      ),
    );
  }
}
