import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import '../../../../core/network/api_client.dart';
import '../../../../core/theme/app_colors.dart';
import '../../../../core/widgets/error_state_widget.dart';
import '../../../../core/widgets/info_row.dart';
import '../../../../core/widgets/section_header.dart';
import '../../../../core/widgets/skeleton_loader.dart';
import '../../../../core/widgets/vahan_components.dart';
import '../../data/fleet_repository.dart';
import '../providers/fleet_provider.dart';

class DriverDetailScreen extends ConsumerStatefulWidget {
  final Driver driver;

  const DriverDetailScreen({super.key, required this.driver});

  @override
  ConsumerState<DriverDetailScreen> createState() => _DriverDetailScreenState();
}

class _DriverDetailScreenState extends ConsumerState<DriverDetailScreen> {
  Map<String, dynamic>? _bundle;
  bool _loading = true;
  bool _busy = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final data =
          await ref.read(fleetRepositoryProvider).getDriverBundle(widget.driver.id);
      if (!mounted) return;
      setState(() {
        _bundle = data;
        _loading = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _error = ApiException.fromDio(e).message;
        _loading = false;
      });
    }
  }

  Future<void> _decideApproval(String action) async {
    String? reason;
    if (action == 'REJECTED') {
      reason = await showVahanReasonDialog(
        context,
        title: 'Reject Driver Verification',
        label: 'Mandatory Rejection Reason *',
        hint: 'Specify why documents/onboarding are rejected...',
        confirmLabel: 'Reject Driver',
      );
      if (reason == null) return;
    }

    setState(() => _busy = true);
    try {
      await ref
          .read(fleetRepositoryProvider)
          .approveDriver(widget.driver.id, action, reason: reason);
      ref.invalidate(driversProvider);
      await _load();
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Driver verification $action')),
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

  Future<void> _changeDriverStatus(String status) async {
    String? reason;
    if (status == 'SUSPENDED') {
      reason = await showVahanReasonDialog(
        context,
        title: 'Suspend Driver Account',
        label: 'Suspension Reason *',
        hint: 'Reason will revoke active driver sessions immediately...',
        confirmLabel: 'Suspend Driver',
      );
      if (reason == null) return;
    } else {
      final ok = await showVahanConfirmDialog(
        context,
        title: 'Activate Driver',
        message: 'Allow ${widget.driver.name} to access trips and the Driver App?',
        confirmLabel: 'Activate',
      );
      if (!ok) return;
    }

    setState(() => _busy = true);
    try {
      await ref
          .read(fleetRepositoryProvider)
          .updateDriverStatus(widget.driver.id, status, reason: reason);
      ref.invalidate(driversProvider);
      await _load();
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Driver status updated to $status')),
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
    final drv = _bundle?['driver'] is Map
        ? Map<String, dynamic>.from(_bundle!['driver'] as Map)
        : <String, dynamic>{};
    final kyc = _bundle?['kyc_docs'] is Map
        ? Map<String, dynamic>.from(_bundle!['kyc_docs'] as Map)
        : <String, dynamic>{};
    final trips = _bundle?['trips'] is List ? _bundle!['trips'] as List : const [];
    final expenses =
        _bundle?['expenses'] is List ? _bundle!['expenses'] as List : const [];

    final name = drv['name']?.toString() ?? widget.driver.name;
    final phone = drv['phone_number']?.toString() ?? widget.driver.phoneNumber;
    final status = (drv['status']?.toString() ?? widget.driver.status).toUpperCase();
    final vStatus =
        (drv['verification_status']?.toString() ?? widget.driver.verificationStatus)
            .toUpperCase();
    final dutyStatus = drv['duty_status']?.toString() ?? 'OFF_DUTY';
    final assignedVehicle =
        drv['assigned_vehicle']?.toString() ?? widget.driver.assignedVehicle ?? 'Unassigned';

    return Scaffold(
      appBar: AppBar(
        title: Text(name),
        actions: [
          IconButton(icon: const Icon(Icons.refresh_rounded), onPressed: _load),
        ],
      ),
      body: _loading
          ? const Padding(
              padding: EdgeInsets.all(16),
              child: SkeletonLoader(height: 300),
            )
          : _error != null
              ? ErrorStateWidget(message: _error!, onRetry: _load)
              : ListView(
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
                              Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Text(name,
                                      style: Theme.of(context)
                                          .textTheme
                                          .titleLarge),
                                  Text(phone,
                                      style: Theme.of(context)
                                          .textTheme
                                          .bodySmall),
                                ],
                              ),
                              VahanStatusBadge.semantic(status),
                            ],
                          ),
                          const SizedBox(height: 12),
                          InfoRow(label: 'Verification Status', value: vStatus),
                          InfoRow(label: 'Duty Status', value: dutyStatus),
                          InfoRow(label: 'Assigned Vehicle', value: assignedVehicle),
                          InfoRow(
                            label: 'Driving Licence',
                            value: drv['license_number']?.toString() ?? 'Not recorded',
                          ),
                          InfoRow(
                            label: 'Licence Expiry',
                            value: drv['license_valid_until']?.toString() ?? 'Missing',
                          ),
                          const SizedBox(height: 12),
                          Row(
                            children: [
                              if (vStatus != 'APPROVED') ...[
                                Expanded(
                                  child: ElevatedButton.icon(
                                    onPressed: _busy
                                        ? null
                                        : () => _decideApproval('APPROVED'),
                                    icon: const Icon(Icons.verified_outlined, size: 16),
                                    label: const Text('Approve KYC'),
                                  ),
                                ),
                                const SizedBox(width: 8),
                                Expanded(
                                  child: OutlinedButton.icon(
                                    onPressed: _busy
                                        ? null
                                        : () => _decideApproval('REJECTED'),
                                    icon: const Icon(Icons.close_rounded,
                                        size: 16, color: AppColors.error),
                                    label: const Text('Reject',
                                        style: TextStyle(color: AppColors.error)),
                                  ),
                                ),
                              ] else ...[
                                Expanded(
                                  child: status == 'SUSPENDED'
                                      ? ElevatedButton.icon(
                                          onPressed: _busy
                                              ? null
                                              : () => _changeDriverStatus('ACTIVE'),
                                          icon: const Icon(Icons.check_circle_outline,
                                              size: 16),
                                          label: const Text('Activate Driver'),
                                        )
                                      : OutlinedButton.icon(
                                          onPressed: _busy
                                              ? null
                                              : () => _changeDriverStatus('SUSPENDED'),
                                          icon: const Icon(Icons.block_rounded,
                                              size: 16, color: AppColors.error),
                                          label: const Text('Suspend Driver',
                                              style:
                                                  TextStyle(color: AppColors.error)),
                                        ),
                                ),
                              ],
                            ],
                          ),
                        ],
                      ),
                    ),
                    const SizedBox(height: 14),

                    // Uploaded KYC Docs Snapshot
                    VahanCard(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Row(
                            mainAxisAlignment: MainAxisAlignment.spaceBetween,
                            children: [
                              const SectionHeader(title: 'Identity & KYC Documents'),
                              TextButton(
                                onPressed: () => context.push('/documents'),
                                child: const Text('Verify in Docs Center'),
                              ),
                            ],
                          ),
                          const SizedBox(height: 6),
                          for (final entry in {
                            'Licence Front': kyc['license_front_url'],
                            'Licence Back': kyc['license_back_url'],
                            'Aadhaar Front': kyc['aadhaar_front_url'],
                            'Aadhaar Back': kyc['aadhaar_back_url'],
                            'Verification Selfie': kyc['selfie_url'],
                          }.entries)
                            InfoRow(
                              label: entry.key,
                              value: entry.value != null &&
                                      entry.value.toString().isNotEmpty
                                  ? 'Uploaded'
                                  : 'Pending Upload',
                            ),
                        ],
                      ),
                    ),
                    const SizedBox(height: 14),

                    // Activity Summary
                    VahanCard(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          const SectionHeader(title: 'Operational Activity'),
                          const SizedBox(height: 10),
                          InfoRow(label: 'Assigned Trips', value: '${trips.length}'),
                          InfoRow(label: 'Expense Claims', value: '${expenses.length}'),
                          const SizedBox(height: 10),
                          SizedBox(
                            width: double.infinity,
                            child: OutlinedButton.icon(
                              onPressed: () => context.push('/tracking'),
                              icon: const Icon(Icons.gps_fixed_rounded, size: 16),
                              label: const Text('Track Driver Location'),
                            ),
                          ),
                        ],
                      ),
                    ),
                  ],
                ),
    );
  }
}
