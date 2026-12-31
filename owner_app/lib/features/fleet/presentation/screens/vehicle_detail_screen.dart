import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:url_launcher/url_launcher.dart';
import '../../../../core/network/api_client.dart';
import '../../../../core/theme/app_colors.dart';
import '../../../../core/widgets/error_state_widget.dart';
import '../../../../core/widgets/info_row.dart';
import '../../../../core/widgets/section_header.dart';
import '../../../../core/widgets/skeleton_loader.dart';
import '../../../../core/widgets/vahan_components.dart';
import '../../data/fleet_repository.dart';
import '../providers/fleet_provider.dart';

class VehicleDetailScreen extends ConsumerStatefulWidget {
  final Vehicle vehicle;

  const VehicleDetailScreen({super.key, required this.vehicle});

  @override
  ConsumerState<VehicleDetailScreen> createState() =>
      _VehicleDetailScreenState();
}

class _VehicleDetailScreenState extends ConsumerState<VehicleDetailScreen> {
  bool _busy = false;

  void _refresh() {
    ref.invalidate(vehicleDetailBundleProvider(widget.vehicle.id));
    ref.invalidate(vehiclesProvider);
  }

  Future<void> _updateStatus(String currentStatus) async {
    final next = await showModalBottomSheet<String>(
      context: context,
      builder: (ctx) => SafeArea(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const ListTile(
              title: Text(
                'Update Vehicle Operational Status',
                style: TextStyle(fontWeight: FontWeight.w700),
              ),
            ),
            for (final s in ['ACTIVE', 'MAINTENANCE', 'INACTIVE'])
              ListTile(
                leading: Icon(
                  s == currentStatus
                      ? Icons.radio_button_checked
                      : Icons.radio_button_off,
                  color: AppColors.primary,
                ),
                title: Text(s),
                onTap: () => Navigator.of(ctx).pop(s),
              ),
          ],
        ),
      ),
    );
    if (next == null || next == currentStatus) return;

    setState(() => _busy = true);
    try {
      await ref
          .read(fleetRepositoryProvider)
          .updateVehicle(widget.vehicle.id, {'status': next});
      _refresh();
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Vehicle marked $next')),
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
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _assignOrUnassignDriver(int? currentDriverId) async {
    if (currentDriverId != null) {
      final confirm = await showVahanConfirmDialog(
        context,
        title: 'Unassign Driver',
        message:
            'Remove the currently assigned driver from ${widget.vehicle.licensePlate}?',
        confirmLabel: 'Unassign',
        confirmColor: AppColors.warning,
      );
      if (!confirm) return;
      setState(() => _busy = true);
      try {
        await ref
            .read(fleetRepositoryProvider)
            .unassignDriverFromVehicle(widget.vehicle.id);
        _refresh();
        if (mounted) {
          ScaffoldMessenger.of(context).showSnackBar(
            const SnackBar(content: Text('Driver unassigned from vehicle')),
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
        if (mounted) setState(() => _busy = false);
      }
      return;
    }

    // Assign new driver
    final drivers = await ref.read(driversProvider.future);
    if (!mounted) return;
    final activeDrivers = drivers
        .where((d) => d.status.toUpperCase() == 'ACTIVE')
        .toList();

    final picked = await showModalBottomSheet<Driver>(
      context: context,
      builder: (ctx) => SafeArea(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const ListTile(
              title: Text(
                'Assign Active Driver',
                style: TextStyle(fontWeight: FontWeight.w700),
              ),
            ),
            if (activeDrivers.isEmpty)
              const Padding(
                padding: EdgeInsets.all(20),
                child: Text('No ACTIVE approved drivers available.'),
              )
            else
              Flexible(
                child: ListView.builder(
                  shrinkWrap: true,
                  itemCount: activeDrivers.length,
                  itemBuilder: (_, idx) {
                    final d = activeDrivers[idx];
                    return ListTile(
                      leading: const Icon(Icons.person_outline_rounded),
                      title: Text(d.name),
                      subtitle: Text(
                        '${d.phoneNumber}${d.assignedVehicle != null ? ' • On ${d.assignedVehicle}' : ''}',
                      ),
                      onTap: () => Navigator.of(ctx).pop(d),
                    );
                  },
                ),
              ),
          ],
        ),
      ),
    );
    if (picked == null) return;

    setState(() => _busy = true);
    try {
      await ref
          .read(fleetRepositoryProvider)
          .assignDriverToVehicle(widget.vehicle.id, picked.id);
      _refresh();
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('${picked.name} assigned successfully')),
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
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _editVehicleSpecs(Vehicle v) async {
    final makeCtrl = TextEditingController(text: v.make);
    final modelCtrl = TextEditingController(text: v.model);
    final tankCtrl = TextEditingController(
      text: v.tankCapacity?.toStringAsFixed(0) ?? '400',
    );
    final saved = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Edit Vehicle Specifications'),
        content: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              TextField(
                controller: makeCtrl,
                decoration: const InputDecoration(labelText: 'Make / Manufacturer'),
              ),
              const SizedBox(height: 10),
              TextField(
                controller: modelCtrl,
                decoration: const InputDecoration(labelText: 'Model'),
              ),
              const SizedBox(height: 10),
              TextField(
                controller: tankCtrl,
                keyboardType: TextInputType.number,
                decoration: const InputDecoration(labelText: 'Fuel Tank Capacity (L)'),
              ),
            ],
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: const Text('Cancel'),
          ),
          ElevatedButton(
            onPressed: () => Navigator.of(ctx).pop(true),
            child: const Text('Save Changes'),
          ),
        ],
      ),
    );

    if (saved == true) {
      setState(() => _busy = true);
      try {
        await ref.read(fleetRepositoryProvider).updateVehicle(
          v.id,
          {
            'make': makeCtrl.text.trim(),
            'model': modelCtrl.text.trim(),
            if (double.tryParse(tankCtrl.text.trim()) != null)
              'tank_capacity': double.parse(tankCtrl.text.trim()),
          },
        );
        _refresh();
        if (mounted) {
          ScaffoldMessenger.of(context).showSnackBar(
            const SnackBar(content: Text('Vehicle specifications updated')),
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
        if (mounted) setState(() => _busy = false);
      }
    }
    makeCtrl.dispose();
    modelCtrl.dispose();
    tankCtrl.dispose();
  }

  Future<void> _deleteVehicle() async {
    final confirm = await showVahanConfirmDialog(
      context,
      title: 'Archive / Delete Vehicle',
      message:
          'Remove ${widget.vehicle.licensePlate} from active fleet operations?',
      confirmLabel: 'Delete',
      confirmColor: AppColors.error,
    );
    if (!confirm) return;

    setState(() => _busy = true);
    try {
      await ref.read(fleetRepositoryProvider).deleteVehicle(widget.vehicle.id);
      ref.invalidate(vehiclesProvider);
      if (mounted) {
        Navigator.of(context).pop();
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Vehicle removed')),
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
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final bundleAsync = ref.watch(vehicleDetailBundleProvider(widget.vehicle.id));

    return Scaffold(
      appBar: AppBar(
        title: Text(widget.vehicle.licensePlate),
        actions: [
          IconButton(
            icon: const Icon(Icons.delete_outline_rounded, color: AppColors.error),
            onPressed: _busy ? null : _deleteVehicle,
            tooltip: 'Delete Vehicle',
          ),
          IconButton(
            icon: const Icon(Icons.refresh_rounded),
            onPressed: _refresh,
          ),
        ],
      ),
      body: bundleAsync.when(
        loading: () => const Padding(
          padding: EdgeInsets.all(16),
          child: SkeletonLoader(height: 360),
        ),
        error: (e, _) => ErrorStateWidget(
          message: e.toString(),
          onRetry: _refresh,
        ),
        data: (bundle) {
          final vMap = bundle['vehicle'] is Map
              ? Map<String, dynamic>.from(bundle['vehicle'] as Map)
              : <String, dynamic>{};
          final v = vMap.isNotEmpty ? Vehicle.fromJson(vMap) : widget.vehicle;
          final insights = bundle['insights'] is Map
              ? Map<String, dynamic>.from(bundle['insights'] as Map)
              : <String, dynamic>{};
          final trips = bundle['trips'] is List ? bundle['trips'] as List : const [];
          final expenses =
              bundle['expenses'] is List ? bundle['expenses'] as List : const [];
          final fuel = bundle['fuel'] is List ? bundle['fuel'] as List : const [];
          final maintenance =
              bundle['maintenance'] is List ? bundle['maintenance'] as List : const [];
          final documents =
              bundle['documents'] is List ? bundle['documents'] as List : const [];

          final activeTrip = insights['active_trip'];
          final location = insights['last_known_location'];

          return RefreshIndicator(
            onRefresh: () async => _refresh(),
            child: ListView(
              padding: const EdgeInsets.fromLTRB(16, 14, 16, 40),
              children: [
                if (_busy) const LinearProgressIndicator(),
                VahanCard(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        mainAxisAlignment: MainAxisAlignment.spaceBetween,
                        children: [
                          Text(
                            '${v.make} ${v.model} ${v.year != null ? '(${v.year})' : ''}',
                            style: Theme.of(context).textTheme.titleMedium,
                          ),
                          VahanStatusBadge.semantic(v.status),
                        ],
                      ),
                      const SizedBox(height: 12),
                      InfoRow(label: 'Registration', value: v.licensePlate),
                      InfoRow(label: 'Vehicle Type', value: v.vehicleType ?? '—'),
                      InfoRow(label: 'Fuel Type', value: v.fuelType ?? 'DIESEL'),
                      InfoRow(
                        label: 'Tank Capacity',
                        value: v.tankCapacity != null ? '${v.tankCapacity!.toInt()} L' : '—',
                      ),
                      InfoRow(
                        label: 'Assigned Driver',
                        value: v.assignedDriverName ??
                            (v.driverId != null ? 'Driver #${v.driverId}' : 'Unassigned'),
                      ),
                      InfoRow(
                        label: 'Telemetry Status',
                        value: '${v.telemetryStatus ?? 'UNAVAILABLE'} (${v.telemetrySource ?? 'NONE'})',
                      ),
                      const SizedBox(height: 12),
                      Wrap(
                        spacing: 8,
                        runSpacing: 8,
                        children: [
                          OutlinedButton.icon(
                            onPressed: _busy ? null : () => _editVehicleSpecs(v),
                            icon: const Icon(Icons.edit_outlined, size: 16),
                            label: const Text('Edit Specs'),
                          ),
                          OutlinedButton.icon(
                            onPressed: _busy ? null : () => _updateStatus(v.status),
                            icon: const Icon(Icons.sync_alt_rounded, size: 16),
                            label: const Text('Status'),
                          ),
                          ElevatedButton.icon(
                            onPressed: _busy
                                ? null
                                : () => _assignOrUnassignDriver(v.driverId),
                            icon: Icon(
                              v.driverId != null
                                  ? Icons.person_remove_outlined
                                  : Icons.person_add_outlined,
                              size: 16,
                            ),
                            label: Text(
                              v.driverId != null ? 'Unassign Driver' : 'Assign Driver',
                            ),
                          ),
                        ],
                      ),
                    ],
                  ),
                ),
                const SizedBox(height: 14),

                // Compliance Expiries
                VahanCard(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        mainAxisAlignment: MainAxisAlignment.spaceBetween,
                        children: [
                          const SectionHeader(title: 'Compliance & Documents'),
                          VahanStatusBadge.semantic(v.complianceSummary),
                        ],
                      ),
                      const SizedBox(height: 10),
                      _ComplianceExpiryRow(label: 'Insurance Expiry', rawDate: v.insuranceExpiry),
                      _ComplianceExpiryRow(label: 'PUC Expiry', rawDate: v.pucExpiry),
                      _ComplianceExpiryRow(label: 'Fitness Expiry', rawDate: v.fitnessExpiry),
                      _ComplianceExpiryRow(label: 'Permit Expiry', rawDate: v.permitExpiry),
                      const SizedBox(height: 10),
                      Row(
                        children: [
                          Expanded(
                            child: OutlinedButton.icon(
                              onPressed: () => context.push('/documents'),
                              icon: const Icon(Icons.upload_file_rounded, size: 16),
                              label: Text('Documents (${documents.length})'),
                            ),
                          ),
                          const SizedBox(width: 8),
                          Expanded(
                            child: OutlinedButton.icon(
                              onPressed: () => context.push(
                                '/copilot?contextType=vehicle&contextId=${v.id}&contextLabel=${Uri.encodeComponent(v.licensePlate)}',
                              ),
                              icon: const Icon(Icons.auto_awesome, size: 16),
                              label: const Text('Ask Copilot'),
                            ),
                          ),
                        ],
                      ),
                    ],
                  ),
                ),
                const SizedBox(height: 14),

                // Economics & GPS
                VahanCard(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const SectionHeader(title: 'Performance, Financials & GPS'),
                      const SizedBox(height: 10),
                      InfoRow(
                        label: 'Current Trip',
                        value: activeTrip is Map
                            ? '${activeTrip['origin']} -> ${activeTrip['destination']}'
                            : 'Idle / Available',
                      ),
                      InfoRow(
                        label: 'Completed Trips',
                        value: '${insights['completed_trips'] ?? trips.length}',
                      ),
                      InfoRow(
                        label: 'Realized Revenue',
                        value: insights['realized_revenue'] != null
                            ? '₹${insights['realized_revenue']}'
                            : '—',
                      ),
                      InfoRow(
                        label: 'Total Expenses',
                        value: insights['total_expenses'] != null
                            ? '₹${insights['total_expenses']}'
                            : '${expenses.length} entries',
                      ),
                      InfoRow(
                        label: 'Fuel Fills / Services',
                        value: '${fuel.length} fuel • ${maintenance.length} services',
                      ),
                      if (location is Map &&
                          location['latitude'] != null &&
                          location['longitude'] != null) ...[
                        const SizedBox(height: 8),
                        SizedBox(
                          width: double.infinity,
                          child: OutlinedButton.icon(
                            icon: const Icon(Icons.map_outlined, size: 16),
                            label: const Text('Open Last Known Position in Maps'),
                            onPressed: () async {
                              final lat = location['latitude'];
                              final lng = location['longitude'];
                              final uri = Uri.parse(
                                'https://www.google.com/maps/search/?api=1&query=$lat,$lng',
                              );
                              if (await canLaunchUrl(uri)) {
                                await launchUrl(uri, mode: LaunchMode.externalApplication);
                              }
                            },
                          ),
                        ),
                      ],
                    ],
                  ),
                ),
              ],
            ),
          );
        },
      ),
    );
  }
}

class _ComplianceExpiryRow extends StatelessWidget {
  final String label;
  final String? rawDate;

  const _ComplianceExpiryRow({
    required this.label,
    required this.rawDate,
  });

  @override
  Widget build(BuildContext context) {
    final trimmed = rawDate?.trim();
    if (trimmed == null || trimmed.isEmpty) {
      return Padding(
        padding: const EdgeInsets.symmetric(vertical: 5),
        child: Row(
          children: [
            Expanded(
              child: Text(
                label,
                style: Theme.of(context).textTheme.bodySmall,
              ),
            ),
            const Text(
              'Missing',
              style: TextStyle(
                color: AppColors.coolGray,
                fontWeight: FontWeight.w600,
                fontSize: 13,
              ),
            ),
          ],
        ),
      );
    }

    final shortDate = trimmed.substring(0, trimmed.length.clamp(0, 10));
    final parsed = DateTime.tryParse(shortDate);
    final Color statusColor;
    final String statusLabel;

    if (parsed == null) {
      statusColor = AppColors.coolGray;
      statusLabel = shortDate;
    } else {
      final now = DateTime.now();
      final today = DateTime(now.year, now.month, now.day);
      final diffDays = DateTime(parsed.year, parsed.month, parsed.day)
          .difference(today)
          .inDays;
      if (diffDays < 0) {
        statusColor = AppColors.statusRed;
        statusLabel = 'Expired';
      } else if (diffDays <= 15) {
        statusColor = AppColors.statusAmber;
        statusLabel = '${diffDays}d left';
      } else {
        statusColor = AppColors.statusGreen;
        statusLabel = 'Valid';
      }
    }

    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 5),
      child: Row(
        children: [
          Expanded(
            child: Text(
              label,
              style: Theme.of(context).textTheme.bodySmall,
            ),
          ),
          Text(
            shortDate,
            style: const TextStyle(
              fontWeight: FontWeight.w600,
              fontSize: 13,
            ),
          ),
          const SizedBox(width: 8),
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
            decoration: BoxDecoration(
              color: statusColor.withValues(alpha: 0.14),
              borderRadius: BorderRadius.circular(10),
              border: Border.all(color: statusColor.withValues(alpha: 0.4)),
            ),
            child: Text(
              statusLabel,
              style: TextStyle(
                color: statusColor,
                fontWeight: FontWeight.w700,
                fontSize: 11,
              ),
            ),
          ),
        ],
      ),
    );
  }
}
