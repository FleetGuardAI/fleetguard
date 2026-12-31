import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import '../../../../core/network/api_client.dart';
import '../../../../core/theme/app_colors.dart';
import '../../../../core/widgets/empty_state_widget.dart';
import '../../../../core/widgets/error_state_widget.dart';
import '../../../../core/widgets/skeleton_loader.dart';
import '../../../../core/widgets/vahan_components.dart';
import '../../../documents/presentation/providers/documents_provider.dart';
import '../../data/fleet_repository.dart';
import '../providers/fleet_provider.dart';
import 'driver_detail_screen.dart';
import 'vehicle_detail_screen.dart';

class FleetScreen extends ConsumerStatefulWidget {
  final int initialTab;
  const FleetScreen({super.key, this.initialTab = 0});

  @override
  ConsumerState<FleetScreen> createState() => _FleetScreenState();
}

class _FleetScreenState extends ConsumerState<FleetScreen>
    with SingleTickerProviderStateMixin {
  late TabController _tabController;
  final _vehicleSearchCtrl = TextEditingController();
  final _driverSearchCtrl = TextEditingController();
  final _hardwareSearchCtrl = TextEditingController();

  @override
  void initState() {
    super.initState();
    _tabController = TabController(
      length: 5,
      vsync: this,
      initialIndex: widget.initialTab.clamp(0, 4),
    );
    _tabController.addListener(() {
      if (mounted) setState(() {});
    });
  }

  @override
  void dispose() {
    _tabController.dispose();
    _vehicleSearchCtrl.dispose();
    _driverSearchCtrl.dispose();
    _hardwareSearchCtrl.dispose();
    super.dispose();
  }

  void _showFleetFilterSheet() {
    final currentStatus = ref.read(vehicleStatusProvider);
    showModalBottomSheet(
      context: context,
      builder: (ctx) => SafeArea(
        child: Padding(
          padding: const EdgeInsets.all(20),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                'Filter Vehicles by Status',
                style: Theme.of(context).textTheme.titleMedium,
              ),
              const SizedBox(height: 12),
              Wrap(
                spacing: 8,
                children: ['ALL', 'ACTIVE', 'MAINTENANCE', 'INACTIVE'].map((s) {
                  final selected = currentStatus == s;
                  return ChoiceChip(
                    label: Text(s),
                    selected: selected,
                    selectedColor: AppColors.mutedGreen,
                    onSelected: (_) {
                      ref.read(vehicleStatusProvider.notifier).state = s;
                      Navigator.of(ctx).pop();
                    },
                  );
                }).toList(),
              ),
            ],
          ),
        ),
      ),
    );
  }

  void _showAddMenu() {
    showModalBottomSheet(
      context: context,
      builder: (ctx) => SafeArea(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const ListTile(
              title: Text(
                'Add Fleet Resource',
                style: TextStyle(fontWeight: FontWeight.w700),
              ),
            ),
            ListTile(
              leading: const Icon(Icons.local_shipping_outlined, color: AppColors.primary),
              title: const Text('Register New Vehicle'),
              subtitle: const Text('Scan RC or enter specs manually'),
              onTap: () {
                Navigator.of(ctx).pop();
                context.push('/fleet/add-truck');
              },
            ),
            ListTile(
              leading: const Icon(Icons.qr_code_2_rounded, color: AppColors.primaryVibrant),
              title: const Text('Invite Driver (QR & WhatsApp)'),
              subtitle: const Text('Generate QR code or share invite link on WhatsApp'),
              onTap: () {
                Navigator.of(ctx).pop();
                context.push('/fleet/invite-driver');
              },
            ),
            ListTile(
              leading: const Icon(Icons.memory_rounded, color: AppColors.charcoalMuted),
              title: const Text('Register GPS Hardware Asset'),
              subtitle: const Text('Link telematics device to a vehicle'),
              onTap: () {
                Navigator.of(ctx).pop();
                context.push('/fleet/add-device');
              },
            ),
          ],
        ),
      ),
    );
  }

  void _showHardwareActions(HardwareAsset asset) {
    showModalBottomSheet(
      context: context,
      builder: (ctx) => SafeArea(
        child: Padding(
          padding: const EdgeInsets.all(20),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                '${asset.model} (${asset.businessId})',
                style: Theme.of(context).textTheme.titleMedium,
              ),
              const SizedBox(height: 4),
              Text(
                'Status: ${asset.connectionStatus} • Operational: ${asset.operationalStatus}',
                style: Theme.of(context).textTheme.bodySmall,
              ),
              const SizedBox(height: 16),
              ListTile(
                leading: const Icon(Icons.wifi_tethering_rounded, color: AppColors.primary),
                title: const Text('Test Live Device Connection'),
                onTap: () async {
                  Navigator.of(ctx).pop();
                  try {
                    final res = await ref
                        .read(fleetRepositoryProvider)
                        .testHardwareConnection(asset.id);
                    if (mounted) {
                      ScaffoldMessenger.of(context).showSnackBar(
                        SnackBar(
                          content: Text(
                            res['message']?.toString() ?? 'Connection test completed',
                          ),
                        ),
                      );
                    }
                    ref.invalidate(hardwareAssetsProvider);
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
                },
              ),
              ListTile(
                leading: const Icon(Icons.link_rounded, color: AppColors.info),
                title: const Text('Reassign Vehicle'),
                onTap: () async {
                  Navigator.of(ctx).pop();
                  await _reassignHardwareVehicle(asset);
                },
              ),
              ListTile(
                leading: const Icon(Icons.link_off_rounded, color: AppColors.error),
                title: const Text('Disconnect Device'),
                onTap: () async {
                  Navigator.of(ctx).pop();
                  final ok = await showVahanConfirmDialog(
                    context,
                    title: 'Disconnect Hardware Asset',
                    message:
                        'Mark ${asset.businessId} disconnected and stop telemetry ingestion?',
                    confirmLabel: 'Disconnect',
                    confirmColor: AppColors.error,
                  );
                  if (!ok) return;
                  try {
                    await ref
                        .read(fleetRepositoryProvider)
                        .disconnectHardwareAsset(asset.id);
                    ref.invalidate(hardwareAssetsProvider);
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
                },
              ),
            ],
          ),
        ),
      ),
    );
  }

  Future<void> _reassignHardwareVehicle(HardwareAsset asset) async {
    final vehicles = await ref.read(vehiclesProvider.future);
    if (!mounted) return;
    final picked = await showModalBottomSheet<Vehicle>(
      context: context,
      builder: (ctx) => SafeArea(
        child: ListView(
          shrinkWrap: true,
          children: [
            const ListTile(
              title: Text(
                'Select Target Vehicle',
                style: TextStyle(fontWeight: FontWeight.w700),
              ),
            ),
            for (final v in vehicles)
              ListTile(
                title: Text(v.licensePlate),
                subtitle: Text('${v.make} ${v.model}'),
                onTap: () => Navigator.of(ctx).pop(v),
              ),
          ],
        ),
      ),
    );
    if (picked == null) return;
    try {
      await ref
          .read(fleetRepositoryProvider)
          .reassignHardwareAsset(asset.id, picked.id);
      ref.invalidate(hardwareAssetsProvider);
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Device assigned to ${picked.licensePlate}')),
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

  @override
  Widget build(BuildContext context) {
    final transfersAsync = ref.watch(fleetTransfersProvider);

    return Scaffold(
      appBar: AppBar(
        title: const Text('Fleet & ULIP'),
        actions: [
          TextButton.icon(
            onPressed: _showAddMenu,
            icon: const Icon(Icons.add_rounded, size: 18),
            label: const Text('Add'),
          ),
          IconButton(
            icon: const Icon(Icons.qr_code_2_rounded),
            tooltip: 'Driver Onboarding QR',
            onPressed: () => context.push('/fleet/invite-driver'),
          ),
          IconButton(
            icon: const Icon(Icons.refresh_rounded),
            onPressed: () {
              ref.invalidate(vehiclesProvider);
              ref.invalidate(driversProvider);
              ref.invalidate(hardwareAssetsProvider);
              ref.invalidate(fleetTransfersProvider);
              ref.invalidate(ownerDocumentsListProvider);
            },
          ),
        ],
        bottom: TabBar(
          controller: _tabController,
          isScrollable: true,
          tabAlignment: TabAlignment.start,
          labelColor: AppColors.primary,
          unselectedLabelColor: AppColors.coolGray,
          indicatorColor: AppColors.primary,
          tabs: const [
            Tab(text: 'Vehicles'),
            Tab(text: 'Drivers'),
            Tab(text: 'Hardware'),
            Tab(text: 'Vehicle Docs'),
            Tab(text: 'Driver Docs'),
          ],
        ),
      ),
      body: Column(
        children: [
          if (transfersAsync.valueOrNull != null &&
              transfersAsync.valueOrNull!
                  .where((t) => (t['status'] ?? '').toString().toUpperCase() == 'PENDING')
                  .isNotEmpty)
            _buildPendingTransferBanner(
              transfersAsync.valueOrNull!
                  .where((t) => (t['status'] ?? '').toString().toUpperCase() == 'PENDING')
                  .toList(),
            ),
          Expanded(
            child: TabBarView(
              controller: _tabController,
              children: [
                _buildVehiclesTab(),
                _buildDriversTab(),
                _buildHardwareTab(),
                _buildScopedDocsTab('VEHICLE'),
                _buildScopedDocsTab('DRIVER'),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildPendingTransferBanner(List<Map<String, dynamic>> pending) {
    return Container(
      margin: const EdgeInsets.fromLTRB(16, 10, 16, 0),
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
      decoration: BoxDecoration(
        color: AppColors.info.withValues(alpha: 0.1),
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: AppColors.info.withValues(alpha: 0.3)),
      ),
      child: Row(
        children: [
          const Icon(Icons.swap_horiz_rounded, color: AppColors.info, size: 20),
          const SizedBox(width: 8),
          Expanded(
            child: Text(
              '${pending.length} driver fleet transfer request(s) awaiting decision',
              style: const TextStyle(
                fontSize: 12,
                fontWeight: FontWeight.w700,
                color: AppColors.info,
              ),
            ),
          ),
          TextButton(
            onPressed: () => _showTransfersSheet(pending),
            child: const Text('Review'),
          ),
        ],
      ),
    );
  }

  void _showTransfersSheet(List<Map<String, dynamic>> pending) {
    showModalBottomSheet(
      context: context,
      builder: (ctx) => SafeArea(
        child: ListView(
          padding: const EdgeInsets.all(16),
          shrinkWrap: true,
          children: [
            Text(
              'Fleet Transfer Requests',
              style: Theme.of(context).textTheme.titleMedium,
            ),
            const SizedBox(height: 12),
            for (final tr in pending)
              Padding(
                padding: const EdgeInsets.only(bottom: 10),
                child: VahanCard(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        tr['driver_name']?.toString() ?? 'Driver #${tr['driver_id']}',
                        style: const TextStyle(fontWeight: FontWeight.w700),
                      ),
                      Text(
                        tr['driver_phone']?.toString() ?? '',
                        style: Theme.of(context).textTheme.bodySmall,
                      ),
                      const SizedBox(height: 10),
                      Row(
                        children: [
                          Expanded(
                            child: ElevatedButton(
                              onPressed: () async {
                                Navigator.of(ctx).pop();
                                try {
                                  await ref
                                      .read(fleetRepositoryProvider)
                                      .decideFleetTransfer(
                                        (tr['id'] as num).toInt(),
                                        true,
                                      );
                                  ref.invalidate(fleetTransfersProvider);
                                  ref.invalidate(driversProvider);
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
                              },
                              child: const Text('Approve'),
                            ),
                          ),
                          const SizedBox(width: 8),
                          Expanded(
                            child: OutlinedButton(
                              onPressed: () async {
                                Navigator.of(ctx).pop();
                                final reason = await showVahanReasonDialog(
                                  context,
                                  title: 'Reject Fleet Transfer',
                                  label: 'Reason (min 3 chars) *',
                                );
                                if (reason == null) return;
                                try {
                                  await ref
                                      .read(fleetRepositoryProvider)
                                      .decideFleetTransfer(
                                        (tr['id'] as num).toInt(),
                                        false,
                                        reason: reason,
                                      );
                                  ref.invalidate(fleetTransfersProvider);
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
                              },
                              child: const Text('Reject',
                                  style: TextStyle(color: AppColors.error)),
                            ),
                          ),
                        ],
                      ),
                    ],
                  ),
                ),
              ),
          ],
        ),
      ),
    );
  }

  Widget _buildVehiclesTab() {
    final vehiclesAsync = ref.watch(vehiclesProvider);
    final selectedStatus = ref.watch(vehicleStatusProvider);

    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 12, 16, 8),
          child: VahanSearchFilterBar(
            controller: _vehicleSearchCtrl,
            hintText: 'Search registration, make, model...',
            onChanged: (v) => ref.read(vehicleSearchProvider.notifier).state = v,
            onClear: () => ref.read(vehicleSearchProvider.notifier).state = '',
            trailingFilterButton: IconButton.outlined(
              icon: Icon(
                Icons.tune_rounded,
                color: selectedStatus != 'ALL' ? AppColors.primary : null,
              ),
              onPressed: _showFleetFilterSheet,
              tooltip: 'Filter Status',
            ),
          ),
        ),
        Expanded(
          child: vehiclesAsync.when(
            loading: () => const Padding(
              padding: EdgeInsets.all(16),
              child: SkeletonLoader(height: 220),
            ),
            error: (e, _) => ErrorStateWidget(
              message: e.toString(),
              onRetry: () => ref.invalidate(vehiclesProvider),
            ),
            data: (vehicles) {
              if (vehicles.isEmpty) {
                return EmptyStateWidget(
                  title: 'No vehicles found',
                  message: _vehicleSearchCtrl.text.isNotEmpty || selectedStatus != 'ALL'
                      ? 'Clear your search or status filter.'
                      : 'Add your first fleet vehicle to begin.',
                  icon: Icons.local_shipping_outlined,
                );
              }
              return RefreshIndicator(
                onRefresh: () async => ref.invalidate(vehiclesProvider),
                child: ListView.separated(
                  padding: const EdgeInsets.fromLTRB(16, 8, 16, 100),
                  itemCount: vehicles.length,
                  separatorBuilder: (_, __) => const SizedBox(height: 10),
                  itemBuilder: (_, idx) {
                    final v = vehicles[idx];
                    return VahanCard(
                      onTap: () => Navigator.of(context).push(
                        MaterialPageRoute(
                          builder: (_) => VehicleDetailScreen(vehicle: v),
                        ),
                      ),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Row(
                            mainAxisAlignment: MainAxisAlignment.spaceBetween,
                            children: [
                              Text(
                                v.licensePlate,
                                style: const TextStyle(
                                  fontWeight: FontWeight.w800,
                                  fontSize: 16,
                                ),
                              ),
                              VahanStatusBadge.semantic(v.status),
                            ],
                          ),
                          const SizedBox(height: 4),
                          Text(
                            '${v.make} ${v.model}${v.year != null ? ' • ${v.year}' : ''}',
                            style: Theme.of(context).textTheme.bodySmall,
                          ),
                          const SizedBox(height: 10),
                          Wrap(
                            spacing: 6,
                            runSpacing: 6,
                            children: [
                              VahanStatusBadge.semantic(
                                'GPS: ${v.telemetryStatus ?? 'UNAVAILABLE'}',
                              ),
                              VahanStatusBadge.semantic(
                                'ULIP: ${v.complianceSummary}',
                              ),
                              if (v.assignedDriverName != null)
                                VahanStatusBadge(
                                  label: v.assignedDriverName!,
                                  color: AppColors.info,
                                  icon: Icons.person_outline,
                                ),
                            ],
                          ),
                          const SizedBox(height: 8),
                          Align(
                            alignment: Alignment.centerRight,
                            child: TextButton.icon(
                              style: TextButton.styleFrom(
                                padding: const EdgeInsets.symmetric(
                                    horizontal: 10, vertical: 4),
                                minimumSize: Size.zero,
                                tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                              ),
                              onPressed: () => _verifyVehicleUlip(v),
                              icon: const Icon(Icons.verified_user_outlined,
                                  size: 16),
                              label: const Text('Verify ULIP VAHAN',
                                  style: TextStyle(fontSize: 12)),
                            ),
                          ),
                        ],
                      ),
                    );
                  },
                ),
              );
            },
          ),
        ),
      ],
    );
  }

  Future<void> _verifyVehicleUlip(Vehicle v) async {
    try {
      final res =
          await ref.read(fleetRepositoryProvider).verifyVehicleUlip(v.id);
      ref.invalidate(vehiclesProvider);
      if (mounted) {
        final status = (res['status'] ?? 'VERIFIED').toString();
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text('ULIP VAHAN (${v.licensePlate}): $status'),
            backgroundColor: status.toUpperCase() == 'EXPIRED'
                ? AppColors.statusRed
                : AppColors.primary,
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
    }
  }

  Widget _buildDriversTab() {
    final driversAsync = ref.watch(driversProvider);
    final query = ref.watch(driverSearchProvider).trim().toLowerCase();

    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 12, 16, 8),
          child: VahanSearchFilterBar(
            controller: _driverSearchCtrl,
            hintText: 'Search driver name or phone...',
            onChanged: (v) => ref.read(driverSearchProvider.notifier).state = v,
            onClear: () => ref.read(driverSearchProvider.notifier).state = '',
          ),
        ),
        Expanded(
          child: driversAsync.when(
            loading: () => const Padding(
              padding: EdgeInsets.all(16),
              child: SkeletonLoader(height: 220),
            ),
            error: (e, _) => ErrorStateWidget(
              message: e.toString(),
              onRetry: () => ref.invalidate(driversProvider),
            ),
            data: (drivers) {
              final filtered = (query.isEmpty
                      ? drivers
                      : drivers
                          .where((d) =>
                              d.name.toLowerCase().contains(query) ||
                              d.phoneNumber.toLowerCase().contains(query))
                          .toList())
                  ..sort((a, b) {
                    int rank(Driver d) {
                      final v = d.verificationStatus.toUpperCase();
                      if (v == 'PENDING_APPROVAL') return 0;
                      if (v == 'PENDING_DOCUMENTS') return 1;
                      if (v == 'REJECTED') return 2;
                      return 3;
                    }

                    return rank(a).compareTo(rank(b));
                  });
              if (filtered.isEmpty) {
                return EmptyStateWidget(
                  title: 'No drivers found',
                  message: 'Invite a driver using a QR code or WhatsApp link.',
                  icon: Icons.person_off_outlined,
                  actionLabel: 'Invite Driver',
                  onAction: () => context.push('/fleet/invite-driver'),
                );
              }
              return RefreshIndicator(
                onRefresh: () async => ref.invalidate(driversProvider),
                child: ListView.separated(
                  padding: const EdgeInsets.fromLTRB(16, 8, 16, 100),
                  itemCount: filtered.length,
                  separatorBuilder: (_, __) => const SizedBox(height: 10),
                  itemBuilder: (_, idx) {
                    final d = filtered[idx];
                    final vStatus = d.verificationStatus.toUpperCase();
                    final needsKycReview = vStatus == 'PENDING_APPROVAL' ||
                        vStatus == 'PENDING_DOCUMENTS' ||
                        vStatus == 'REJECTED';
                    return VahanCard(
                      borderColor: vStatus == 'PENDING_APPROVAL'
                          ? AppColors.statusAmber.withValues(alpha: 0.6)
                          : null,
                      onTap: () => Navigator.of(context).push(
                        MaterialPageRoute(
                          builder: (_) => DriverDetailScreen(driver: d),
                        ),
                      ),
                      child: Row(
                        children: [
                          CircleAvatar(
                            backgroundColor: AppColors.mutedGreen,
                            child: Text(
                              d.name.isNotEmpty ? d.name[0].toUpperCase() : 'D',
                              style: const TextStyle(
                                color: AppColors.primary,
                                fontWeight: FontWeight.w800,
                              ),
                            ),
                          ),
                          const SizedBox(width: 12),
                          Expanded(
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Text(
                                  d.name,
                                  style: const TextStyle(
                                    fontWeight: FontWeight.w700,
                                    fontSize: 15,
                                  ),
                                ),
                                Text(
                                  '${d.phoneNumber}${d.assignedVehicle != null ? ' • ${d.assignedVehicle}' : ''}',
                                  style: Theme.of(context).textTheme.bodySmall,
                                ),
                                const SizedBox(height: 6),
                                Wrap(
                                  spacing: 6,
                                  runSpacing: 6,
                                  children: [
                                    VahanStatusBadge.semantic(d.status),
                                    VahanStatusBadge.semantic(
                                      'KYC: ${d.verificationStatus}',
                                    ),
                                  ],
                                ),
                              ],
                            ),
                          ),
                          if (needsKycReview)
                            TextButton(
                              onPressed: () => Navigator.of(context).push(
                                MaterialPageRoute(
                                  builder: (_) => DriverDetailScreen(driver: d),
                                ),
                              ),
                              child: Text(
                                vStatus == 'PENDING_APPROVAL'
                                    ? 'Review KYC'
                                    : 'View KYC',
                                style: const TextStyle(
                                  fontWeight: FontWeight.w700,
                                  fontSize: 12,
                                ),
                              ),
                            )
                          else
                            const Icon(Icons.chevron_right_rounded),
                        ],
                      ),
                    );
                  },
                ),
              );
            },
          ),
        ),
      ],
    );
  }

  Widget _buildHardwareTab() {
    final assetsAsync = ref.watch(hardwareAssetsProvider);
    final query = ref.watch(hardwareSearchProvider).trim().toLowerCase();

    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 12, 16, 8),
          child: VahanSearchFilterBar(
            controller: _hardwareSearchCtrl,
            hintText: 'Search device ID or model...',
            onChanged: (v) => ref.read(hardwareSearchProvider.notifier).state = v,
            onClear: () => ref.read(hardwareSearchProvider.notifier).state = '',
          ),
        ),
        Expanded(
          child: assetsAsync.when(
            loading: () => const Padding(
              padding: EdgeInsets.all(16),
              child: SkeletonLoader(height: 200),
            ),
            error: (e, _) => ErrorStateWidget(
              message: e.toString(),
              onRetry: () => ref.invalidate(hardwareAssetsProvider),
            ),
            data: (assets) {
              final filtered = query.isEmpty
                  ? assets
                  : assets
                      .where((a) =>
                          a.businessId.toLowerCase().contains(query) ||
                          a.model.toLowerCase().contains(query))
                      .toList();
              if (filtered.isEmpty) {
                return const EmptyStateWidget(
                  title: 'No GPS hardware registered',
                  message: 'Register a telematics device to track vehicles live.',
                  icon: Icons.sensors_off_rounded,
                );
              }
              return RefreshIndicator(
                onRefresh: () async => ref.invalidate(hardwareAssetsProvider),
                child: ListView.separated(
                  padding: const EdgeInsets.fromLTRB(16, 8, 16, 100),
                  itemCount: filtered.length,
                  separatorBuilder: (_, __) => const SizedBox(height: 10),
                  itemBuilder: (_, idx) {
                    final a = filtered[idx];
                    return VahanCard(
                      onTap: () => _showHardwareActions(a),
                      child: Row(
                        children: [
                          Container(
                            padding: const EdgeInsets.all(10),
                            decoration: BoxDecoration(
                              color: AppColors.mutedGreen,
                              borderRadius: BorderRadius.circular(12),
                            ),
                            child: const Icon(
                              Icons.gps_fixed_rounded,
                              color: AppColors.primary,
                            ),
                          ),
                          const SizedBox(width: 12),
                          Expanded(
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Text(
                                  a.model,
                                  style: const TextStyle(fontWeight: FontWeight.w700),
                                ),
                                Text(
                                  'ID: ${a.businessId}${a.currentVehicleId != null ? ' • Vehicle #${a.currentVehicleId}' : ' • Unassigned'}',
                                  style: Theme.of(context).textTheme.bodySmall,
                                ),
                                const SizedBox(height: 4),
                                VahanStatusBadge.semantic(a.connectionStatus),
                              ],
                            ),
                          ),
                          const Icon(Icons.more_vert_rounded),
                        ],
                      ),
                    );
                  },
                ),
              );
            },
          ),
        ),
      ],
    );
  }

  Widget _buildScopedDocsTab(String targetType) {
    final docsAsync = ref.watch(ownerDocumentsListProvider);

    return docsAsync.when(
      loading: () => const Padding(
        padding: EdgeInsets.all(16),
        child: SkeletonLoader(height: 200),
      ),
      error: (e, _) => ErrorStateWidget(
        message: e.toString(),
        onRetry: () => ref.invalidate(ownerDocumentsListProvider),
      ),
      data: (docs) {
        final scoped = docs
            .where((d) =>
                (d['target_type'] ?? '').toString().toUpperCase() == targetType)
            .toList();
        return Column(
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 12, 16, 8),
              child: Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  Text(
                    '${scoped.length} $targetType Document(s)',
                    style: Theme.of(context).textTheme.titleMedium,
                  ),
                  ElevatedButton.icon(
                    style: ElevatedButton.styleFrom(
                      minimumSize: const Size(0, 38),
                      padding: const EdgeInsets.symmetric(horizontal: 12),
                    ),
                    onPressed: () => context.push('/documents'),
                    icon: const Icon(Icons.folder_open_rounded, size: 16),
                    label: const Text('Open Document Center'),
                  ),
                ],
              ),
            ),
            Expanded(
              child: scoped.isEmpty
                  ? EmptyStateWidget(
                      title: 'No $targetType documents uploaded',
                      message: 'Upload and verify mandatory compliance documents.',
                      icon: Icons.description_outlined,
                    )
                  : ListView.separated(
                      padding: const EdgeInsets.fromLTRB(16, 4, 16, 100),
                      itemCount: scoped.length,
                      separatorBuilder: (_, __) => const SizedBox(height: 10),
                      itemBuilder: (_, idx) {
                        final doc = scoped[idx];
                        return VahanCard(
                          onTap: () => context.push('/documents'),
                          child: Row(
                            children: [
                              const Icon(Icons.article_outlined, color: AppColors.primary),
                              const SizedBox(width: 12),
                              Expanded(
                                child: Column(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    Text(
                                      doc['name']?.toString() ??
                                          doc['category']?.toString() ??
                                          'Document',
                                      style: const TextStyle(fontWeight: FontWeight.w700),
                                    ),
                                    Text(
                                      'Expiry: ${doc['expiry_date'] ?? 'Not specified'}',
                                      style: Theme.of(context).textTheme.bodySmall,
                                    ),
                                  ],
                                ),
                              ),
                              VahanStatusBadge.semantic(
                                (doc['expiry_status'] ??
                                        doc['verification_status'] ??
                                        'PENDING')
                                    .toString(),
                              ),
                            ],
                          ),
                        );
                      },
                    ),
            ),
          ],
        );
      },
    );
  }
}
