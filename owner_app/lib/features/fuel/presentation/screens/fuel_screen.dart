import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../../core/network/api_client.dart';
import '../../../../core/theme/app_colors.dart';
import '../../../../core/widgets/empty_state_widget.dart';
import '../../../../core/widgets/error_state_widget.dart';
import '../../../../core/widgets/skeleton_loader.dart';
import '../../../../core/widgets/vahan_components.dart';
import '../../../fleet/presentation/providers/fleet_provider.dart';
import '../../data/fuel_repository.dart';

class FuelScreen extends ConsumerStatefulWidget {
  const FuelScreen({super.key});

  @override
  ConsumerState<FuelScreen> createState() => _FuelScreenState();
}

class _FuelScreenState extends ConsumerState<FuelScreen>
    with SingleTickerProviderStateMixin {
  late TabController _tabCtrl;

  @override
  void initState() {
    super.initState();
    _tabCtrl = TabController(length: 2, vsync: this);
  }

  @override
  void dispose() {
    _tabCtrl.dispose();
    super.dispose();
  }

  void _refresh() {
    ref.invalidate(fuelDashboardProvider);
    ref.invalidate(fuelTransactionsProvider);
    ref.invalidate(fuelAlertsProvider);
  }

  Future<void> _showAddFuelDialog() async {
    final vehicles = await ref.read(vehiclesProvider.future);
    final drivers = await ref.read(driversProvider.future);
    if (!mounted) return;

    int? vehicleId = vehicles.isNotEmpty ? vehicles.first.id : null;
    int? driverId;
    final litersCtrl = TextEditingController();
    final priceCtrl = TextEditingController(text: '92.0');
    final odoCtrl = TextEditingController();
    final stationCtrl = TextEditingController();
    final formKey = GlobalKey<FormState>();

    final saved = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDialogState) => AlertDialog(
          title: const Text('Record Fuel Fill'),
          content: Form(
            key: formKey,
            child: SingleChildScrollView(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  DropdownButtonFormField<int?>(
                    value: vehicleId,
                    decoration: const InputDecoration(labelText: 'Vehicle *'),
                    items: vehicles
                        .map((v) => DropdownMenuItem<int?>(
                              value: v.id,
                              child: Text(v.licensePlate),
                            ))
                        .toList(),
                    onChanged: (v) => setDialogState(() => vehicleId = v),
                    validator: (v) => v == null ? 'Vehicle required' : null,
                  ),
                  const SizedBox(height: 10),
                  DropdownButtonFormField<int?>(
                    value: driverId,
                    decoration: const InputDecoration(labelText: 'Driver (Optional)'),
                    items: [
                      const DropdownMenuItem<int?>(
                          value: null, child: Text('Unassigned')),
                      ...drivers.map((d) => DropdownMenuItem<int?>(
                            value: d.id,
                            child: Text(d.name),
                          )),
                    ],
                    onChanged: (v) => setDialogState(() => driverId = v),
                  ),
                  const SizedBox(height: 10),
                  Row(
                    children: [
                      Expanded(
                        child: TextFormField(
                          controller: litersCtrl,
                          keyboardType: TextInputType.number,
                          decoration: const InputDecoration(labelText: 'Liters *'),
                          validator: (v) =>
                              (double.tryParse(v ?? '') ?? 0) <= 0 ? 'Required' : null,
                        ),
                      ),
                      const SizedBox(width: 8),
                      Expanded(
                        child: TextFormField(
                          controller: priceCtrl,
                          keyboardType: TextInputType.number,
                          decoration: const InputDecoration(labelText: '₹ / Liter *'),
                          validator: (v) =>
                              (double.tryParse(v ?? '') ?? 0) <= 0 ? 'Required' : null,
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 10),
                  TextFormField(
                    controller: stationCtrl,
                    decoration: const InputDecoration(labelText: 'Fuel Station'),
                  ),
                  const SizedBox(height: 10),
                  TextFormField(
                    controller: odoCtrl,
                    keyboardType: TextInputType.number,
                    decoration:
                        const InputDecoration(labelText: 'Odometer Reading (km)'),
                  ),
                ],
              ),
            ),
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.of(ctx).pop(false),
              child: const Text('Cancel'),
            ),
            ElevatedButton(
              onPressed: () {
                if (formKey.currentState?.validate() ?? false) {
                  Navigator.of(ctx).pop(true);
                }
              },
              child: const Text('Save Entry'),
            ),
          ],
        ),
      ),
    );

    if (saved == true && vehicleId != null) {
      final liters = double.parse(litersCtrl.text.trim());
      final ppl = double.parse(priceCtrl.text.trim());
      try {
        await ref.read(fuelRepositoryProvider).addFuelTransaction({
          'vehicle_id': vehicleId,
          if (driverId != null) 'driver_id': driverId,
          'amount_liters': liters,
          'price_per_liter': ppl,
          'total_cost': liters * ppl,
          'transaction_type': 'FILL',
          if (stationCtrl.text.trim().isNotEmpty)
            'fuel_station': stationCtrl.text.trim(),
          if (double.tryParse(odoCtrl.text.trim()) != null)
            'odometer': double.parse(odoCtrl.text.trim()),
        });
        _refresh();
        if (mounted) {
          ScaffoldMessenger.of(context).showSnackBar(
            const SnackBar(content: Text('Fuel record & expense synchronized')),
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
      }
    }

    litersCtrl.dispose();
    priceCtrl.dispose();
    odoCtrl.dispose();
    stationCtrl.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final dashAsync = ref.watch(fuelDashboardProvider);
    final txAsync = ref.watch(fuelTransactionsProvider);
    final alertsAsync = ref.watch(fuelAlertsProvider);

    return Scaffold(
      appBar: AppBar(
        title: const Text('Fuel Management'),
        actions: [
          IconButton(icon: const Icon(Icons.refresh_rounded), onPressed: _refresh),
        ],
        bottom: TabBar(
          controller: _tabCtrl,
          labelColor: AppColors.primary,
          unselectedLabelColor: AppColors.coolGray,
          indicatorColor: AppColors.primary,
          tabs: const [
            Tab(text: 'Fuel Entries'),
            Tab(text: 'Alerts & Discrepancies'),
          ],
        ),
      ),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: _showAddFuelDialog,
        backgroundColor: AppColors.primary,
        foregroundColor: Colors.white,
        icon: const Icon(Icons.local_gas_station_rounded),
        label: const Text('Record Fuel'),
      ),
      body: Column(
        children: [
          if (dashAsync.valueOrNull != null)
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 12, 16, 4),
              child: Row(
                children: [
                  Expanded(
                    child: VahanKpiTile(
                      label: 'Total Spend (30d)',
                      value: '₹${dashAsync.valueOrNull!['total_fuel_cost'] ?? 0}',
                      icon: Icons.currency_rupee_rounded,
                    ),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: VahanKpiTile(
                      label: 'Volume Filled',
                      value: '${dashAsync.valueOrNull!['total_liters'] ?? 0} L',
                      icon: Icons.water_drop_outlined,
                      accentColor: AppColors.statusBlue,
                    ),
                  ),
                ],
              ),
            ),
          Expanded(
            child: TabBarView(
              controller: _tabCtrl,
              children: [
                txAsync.when(
                  loading: () => const Padding(
                    padding: EdgeInsets.all(16),
                    child: SkeletonLoader(height: 220),
                  ),
                  error: (e, _) =>
                      ErrorStateWidget(message: e.toString(), onRetry: _refresh),
                  data: (rows) {
                    if (rows.isEmpty) {
                      return const EmptyStateWidget(
                        title: 'No fuel fills logged',
                        message: 'Tap Record Fuel to add a fill entry.',
                        icon: Icons.local_gas_station_outlined,
                      );
                    }
                    return ListView.separated(
                      padding: const EdgeInsets.fromLTRB(16, 10, 16, 100),
                      itemCount: rows.length,
                      separatorBuilder: (_, __) => const SizedBox(height: 10),
                      itemBuilder: (_, idx) {
                        final r = Map<String, dynamic>.from(rows[idx] as Map);
                        return VahanCard(
                          child: Row(
                            children: [
                              const Icon(Icons.local_gas_station_rounded,
                                  color: AppColors.primary),
                              const SizedBox(width: 12),
                              Expanded(
                                child: Column(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    Text(
                                      r['vehicle_plate']?.toString() ??
                                          'Vehicle #${r['vehicle_id']}',
                                      style: const TextStyle(fontWeight: FontWeight.w700),
                                    ),
                                    Text(
                                      '${r['amount_liters'] ?? 0} L • ${r['fuel_station'] ?? 'Station'}',
                                      style: Theme.of(context).textTheme.bodySmall,
                                    ),
                                  ],
                                ),
                              ),
                              Text(
                                '₹${r['total_cost'] ?? 0}',
                                style: const TextStyle(
                                  fontWeight: FontWeight.w800,
                                  color: AppColors.primary,
                                ),
                              ),
                            ],
                          ),
                        );
                      },
                    );
                  },
                ),
                alertsAsync.when(
                  loading: () => const Padding(
                    padding: EdgeInsets.all(16),
                    child: SkeletonLoader(height: 200),
                  ),
                  error: (e, _) =>
                      ErrorStateWidget(message: e.toString(), onRetry: _refresh),
                  data: (alerts) {
                    if (alerts.isEmpty) {
                      return const EmptyStateWidget(
                        title: 'Zero fuel theft alerts',
                        message: 'No siphon or fuel discrepancies detected.',
                        icon: Icons.verified_user_outlined,
                      );
                    }
                    return ListView.separated(
                      padding: const EdgeInsets.fromLTRB(16, 10, 16, 100),
                      itemCount: alerts.length,
                      separatorBuilder: (_, __) => const SizedBox(height: 10),
                      itemBuilder: (_, idx) {
                        final a = Map<String, dynamic>.from(alerts[idx] as Map);
                        final id = (a['id'] as num).toInt();
                        final status = (a['status'] ?? 'OPEN').toString().toUpperCase();
                        return VahanCard(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Row(
                                mainAxisAlignment:
                                    MainAxisAlignment.spaceBetween,
                                children: [
                                  Text(
                                    a['alert_type']?.toString() ?? 'Fuel Alert',
                                    style: const TextStyle(fontWeight: FontWeight.w700),
                                  ),
                                  VahanStatusBadge.semantic(status),
                                ],
                              ),
                              const SizedBox(height: 4),
                              Text(
                                a['description']?.toString() ?? '',
                                style: Theme.of(context).textTheme.bodySmall,
                              ),
                              if (status != 'RESOLVED') ...[
                                const SizedBox(height: 8),
                                Row(
                                  children: [
                                    OutlinedButton(
                                      onPressed: () async {
                                        await ref
                                            .read(fuelRepositoryProvider)
                                            .acknowledgeAlert(id);
                                        _refresh();
                                      },
                                      child: const Text('Acknowledge'),
                                    ),
                                    const SizedBox(width: 8),
                                    ElevatedButton(
                                      onPressed: () async {
                                        final notes = await showVahanReasonDialog(
                                          context,
                                          title: 'Resolve Fuel Alert',
                                          label: 'Resolution Notes *',
                                          confirmLabel: 'Resolve',
                                          confirmColor: AppColors.primary,
                                        );
                                        if (notes == null) return;
                                        await ref
                                            .read(fuelRepositoryProvider)
                                            .resolveAlert(id, notes: notes);
                                        _refresh();
                                      },
                                      child: const Text('Resolve'),
                                    ),
                                  ],
                                ),
                              ],
                            ],
                          ),
                        );
                      },
                    );
                  },
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}
