import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import '../../../../core/network/api_client.dart';
import '../../../../core/theme/app_colors.dart';
import '../../../../core/widgets/vahan_components.dart';
import '../../../dashboard/presentation/providers/dashboard_provider.dart';

class OperationsScreen extends ConsumerWidget {
  const OperationsScreen({super.key});

  Future<void> _openSosMonitor(BuildContext context, WidgetRef ref) async {
    final dio = ref.read(apiClientProvider).dio;
    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setSheetState) {
          return DraggableScrollableSheet(
            expand: false,
            initialChildSize: 0.6,
            builder: (_, scrollCtrl) => FutureBuilder(
              future: dio.get('/api/v1/sos/active'),
              builder: (context, snapshot) {
                if (snapshot.connectionState == ConnectionState.waiting) {
                  return const Center(child: CircularProgressIndicator());
                }
                if (snapshot.hasError) {
                  return Center(
                    child: Padding(
                      padding: const EdgeInsets.all(20),
                      child: Text(ApiException.fromDio(snapshot.error!).message),
                    ),
                  );
                }
                final items = snapshot.data?.data is List
                    ? snapshot.data!.data as List
                    : const [];
                if (items.isEmpty) {
                  return const Center(
                    child: Text('No active SOS emergency alerts.'),
                  );
                }
                return ListView(
                  controller: scrollCtrl,
                  padding: const EdgeInsets.all(16),
                  children: [
                    Text(
                      'Active Emergency SOS Alerts',
                      style: Theme.of(context).textTheme.titleMedium,
                    ),
                    const SizedBox(height: 12),
                    for (final raw in items.whereType<Map>())
                      Padding(
                        padding: const EdgeInsets.only(bottom: 10),
                        child: VahanCard(
                          borderColor: AppColors.error.withValues(alpha: 0.4),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Row(
                                mainAxisAlignment:
                                    MainAxisAlignment.spaceBetween,
                                children: [
                                  Text(
                                    'Driver #${raw['driver_id']} • Vehicle #${raw['vehicle_id'] ?? 'N/A'}',
                                    style: const TextStyle(
                                      fontWeight: FontWeight.w800,
                                      color: AppColors.error,
                                    ),
                                  ),
                                  VahanStatusBadge.semantic(
                                    raw['status']?.toString() ?? 'ACTIVE',
                                  ),
                                ],
                              ),
                              const SizedBox(height: 6),
                              Text(raw['message']?.toString() ?? 'SOS triggered'),
                              const SizedBox(height: 10),
                              ElevatedButton(
                                style: ElevatedButton.styleFrom(
                                  backgroundColor: AppColors.primary,
                                ),
                                onPressed: () async {
                                  final notes = await showVahanReasonDialog(
                                    context,
                                    title: 'Resolve SOS Alert',
                                    label: 'Resolution Notes *',
                                    confirmLabel: 'Resolve',
                                    confirmColor: AppColors.primary,
                                  );
                                  if (notes == null) return;
                                  await dio.post(
                                    '/api/v1/sos/${raw['id']}/resolve',
                                    data: {'notes': notes},
                                  );
                                  setSheetState(() {});
                                },
                                child: const Text('Mark Resolved'),
                              ),
                            ],
                          ),
                        ),
                      ),
                  ],
                );
              },
            ),
          );
        },
      ),
    );
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final kpisAsync = ref.watch(dashboardKPIsProvider);
    final kpis = kpisAsync.valueOrNull;

    final modules = [
      _OpsModule(
        title: 'Trips & Dispatch',
        subtitle: '${kpis?.activeTrips ?? 0} ongoing • Create, assign, POD & routes',
        icon: Icons.route_rounded,
        color: AppColors.primary,
        route: '/trips',
      ),
      _OpsModule(
        title: 'Expense Approvals',
        subtitle: '${kpis?.pendingExpensesCount ?? 0} awaiting review • Receipts & payouts',
        icon: Icons.receipt_long_rounded,
        color: AppColors.statusAmber,
        route: '/finance',
      ),
      _OpsModule(
        title: 'Fuel Management',
        subtitle: 'Refill entries, mileage & theft alerts',
        icon: Icons.local_gas_station_rounded,
        color: AppColors.primaryVibrant,
        route: '/fuel',
      ),
      _OpsModule(
        title: 'Payments & Vendors',
        subtitle: 'Settlements, driver advances & KYC vendors',
        icon: Icons.payments_outlined,
        color: AppColors.statusBlue,
        route: '/payments',
      ),
      _OpsModule(
        title: 'Maintenance & Spares',
        subtitle: '${kpis?.maintenanceVehicles ?? 0} in workshop • Schedules & breakdowns',
        icon: Icons.build_circle_outlined,
        color: AppColors.charcoalMuted,
        route: '/maintenance',
      ),
      _OpsModule(
        title: 'Document Center',
        subtitle: 'Mandatory expiry tracking, verify & upload',
        icon: Icons.folder_copy_outlined,
        color: AppColors.primaryDark,
        route: '/documents',
      ),
      _OpsModule(
        title: 'Live GPS Tracking',
        subtitle: '${kpis?.gpsIssueVehicles ?? 0} GPS offline • Live map & route playback',
        icon: Icons.gps_fixed_rounded,
        color: AppColors.statusBlue,
        route: '/tracking',
      ),
    ];

    return Scaffold(
      appBar: AppBar(
        title: const Text('Operations Control'),
        actions: [
          TextButton.icon(
            onPressed: () => _openSosMonitor(context, ref),
            icon: const Icon(Icons.sos_rounded, color: AppColors.error),
            label: const Text('SOS', style: TextStyle(color: AppColors.error)),
          ),
        ],
      ),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: () => context.push('/trips/create'),
        backgroundColor: AppColors.primary,
        foregroundColor: Colors.white,
        icon: const Icon(Icons.add_road_rounded),
        label: const Text('New Trip'),
      ),
      body: ListView.separated(
        padding: const EdgeInsets.fromLTRB(16, 14, 16, 100),
        itemCount: modules.length,
        separatorBuilder: (_, __) => const SizedBox(height: 10),
        itemBuilder: (_, idx) {
          final m = modules[idx];
          return VahanCard(
            onTap: () => context.push(m.route),
            padding: const EdgeInsets.all(16),
            child: Row(
              children: [
                Container(
                  padding: const EdgeInsets.all(12),
                  decoration: BoxDecoration(
                    color: m.color.withValues(alpha: 0.12),
                    borderRadius: BorderRadius.circular(14),
                  ),
                  child: Icon(m.icon, color: m.color, size: 24),
                ),
                const SizedBox(width: 14),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        m.title,
                        style: const TextStyle(
                          fontWeight: FontWeight.w700,
                          fontSize: 15,
                        ),
                      ),
                      const SizedBox(height: 2),
                      Text(
                        m.subtitle,
                        style: Theme.of(context).textTheme.bodySmall,
                      ),
                    ],
                  ),
                ),
                const Icon(
                  Icons.arrow_forward_ios_rounded,
                  size: 14,
                  color: AppColors.coolGray,
                ),
              ],
            ),
          );
        },
      ),
    );
  }
}

class _OpsModule {
  final String title;
  final String subtitle;
  final IconData icon;
  final Color color;
  final String route;

  const _OpsModule({
    required this.title,
    required this.subtitle,
    required this.icon,
    required this.color,
    required this.route,
  });
}
