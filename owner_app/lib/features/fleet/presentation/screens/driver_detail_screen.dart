import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../../core/theme/app_colors.dart';
import '../../data/fleet_repository.dart';
import '../providers/fleet_provider.dart';

class DriverDetailScreen extends ConsumerStatefulWidget {
  final Driver driver;

  const DriverDetailScreen({super.key, required this.driver});

  @override
  ConsumerState<DriverDetailScreen> createState() => _DriverDetailScreenState();
}

class _DriverDetailScreenState extends ConsumerState<DriverDetailScreen> {
  Map<String, dynamic>? _detail;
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
      final data = await ref.read(fleetRepositoryProvider).getDriverDetail(widget.driver.id);
      if (!mounted) return;
      setState(() {
        _detail = data;
        _loading = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _error = e.toString().replaceFirst('Exception: ', '');
        _loading = false;
      });
    }
  }

  Future<void> _decideApproval(String action) async {
    String? reason;
    if (action == 'REJECTED') {
      final ctrl = TextEditingController();
      final ok = await showDialog<bool>(
        context: context,
        builder: (ctx) => AlertDialog(
          title: const Text('Reject Driver Verification'),
          content: TextField(
            controller: ctrl,
            maxLines: 2,
            decoration: const InputDecoration(
              labelText: 'Rejection Reason *',
              border: OutlineInputBorder(),
            ),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
            ElevatedButton(
              style: ElevatedButton.styleFrom(backgroundColor: AppColors.statusRed),
              onPressed: () => Navigator.pop(ctx, true),
              child: const Text('Reject'),
            ),
          ],
        ),
      );
      if (ok != true || ctrl.text.trim().isEmpty) return;
      reason = ctrl.text.trim();
    }

    setState(() => _busy = true);
    try {
      await ref.read(fleetRepositoryProvider).approveDriver(widget.driver.id, action, reason: reason);
      ref.invalidate(driversProvider);
      await _load();
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Driver verification $action'), backgroundColor: Colors.green),
        );
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('$e'), backgroundColor: Colors.red),
        );
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _changeDriverStatus(String status) async {
    setState(() => _busy = true);
    try {
      await ref.read(fleetRepositoryProvider).updateDriverStatus(widget.driver.id, status);
      ref.invalidate(driversProvider);
      await _load();
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Driver status set to $status'), backgroundColor: Colors.green),
        );
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('$e'), backgroundColor: Colors.red),
        );
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final name = _detail?['name']?.toString() ?? widget.driver.name;
    final phone = _detail?['phone_number']?.toString() ?? widget.driver.phoneNumber;
    final status = (_detail?['status']?.toString() ?? widget.driver.status).toUpperCase();
    final vStatus = (_detail?['verification_status']?.toString() ?? 'PENDING').toUpperCase();
    final license = _detail?['license_number']?.toString() ?? 'Not provided';
    final licenseExpiry = _detail?['license_valid_until']?.toString() ?? 'Not recorded';
    final dutyStatus = _detail?['duty_status']?.toString() ?? 'OFF_DUTY';

    return Scaffold(
      backgroundColor: isDark ? AppColors.darkBackground : AppColors.lightBackground,
      appBar: AppBar(
        title: Text(name, style: TextStyle(color: isDark ? AppColors.darkOnSurface : AppColors.lightOnSurface)),
        backgroundColor: isDark ? AppColors.darkCardBackground : AppColors.lightCardBackground,
        iconTheme: IconThemeData(color: isDark ? AppColors.darkOnSurface : AppColors.lightOnSurface),
        elevation: 0,
        actions: [
          IconButton(icon: const Icon(Icons.refresh), onPressed: _load),
        ],
      ),
      body: _loading
          ? const Center(child: CircularProgressIndicator())
          : _error != null
              ? Center(child: Text('Error: $_error'))
              : ListView(
                  padding: const EdgeInsets.all(16),
                  children: [
                    _buildInfoCard('Driver Profile & Status', [
                      _buildRow('Phone Number', phone, isDark),
                      _buildRow('Account Status', status, isDark),
                      _buildRow('KYC Verification', vStatus, isDark),
                      _buildRow('Duty Status', dutyStatus, isDark),
                    ], isDark),
                    const SizedBox(height: 16),
                    _buildInfoCard('License & Compliance', [
                      _buildRow('License Number', license, isDark),
                      _buildRow('License Valid Until', licenseExpiry, isDark),
                      _buildRow('Safety Score', '${_detail?['safety_score'] ?? 100}%', isDark),
                    ], isDark),
                    const SizedBox(height: 20),
                    if (_busy)
                      const Center(child: CircularProgressIndicator())
                    else ...[
                      if (vStatus != 'APPROVED')
                        Row(
                          children: [
                            Expanded(
                              child: ElevatedButton.icon(
                                style: ElevatedButton.styleFrom(backgroundColor: AppColors.statusGreen, foregroundColor: Colors.white),
                                onPressed: () => _decideApproval('APPROVED'),
                                icon: const Icon(Icons.verified),
                                label: const Text('Approve KYC'),
                              ),
                            ),
                            const SizedBox(width: 12),
                            Expanded(
                              child: OutlinedButton.icon(
                                style: OutlinedButton.styleFrom(foregroundColor: AppColors.statusRed),
                                onPressed: () => _decideApproval('REJECTED'),
                                icon: const Icon(Icons.close),
                                label: const Text('Reject KYC'),
                              ),
                            ),
                          ],
                        ),
                      const SizedBox(height: 12),
                      Row(
                        children: [
                          if (status != 'ACTIVE')
                            Expanded(
                              child: ElevatedButton.icon(
                                style: ElevatedButton.styleFrom(backgroundColor: AppColors.primary, foregroundColor: Colors.white),
                                onPressed: () => _changeDriverStatus('ACTIVE'),
                                icon: const Icon(Icons.check_circle_outline),
                                label: const Text('Activate Driver'),
                              ),
                            ),
                          if (status != 'SUSPENDED') ...[
                            if (status != 'ACTIVE') const SizedBox(width: 12),
                            Expanded(
                              child: OutlinedButton.icon(
                                style: OutlinedButton.styleFrom(foregroundColor: AppColors.statusRed),
                                onPressed: () => _changeDriverStatus('SUSPENDED'),
                                icon: const Icon(Icons.block),
                                label: const Text('Suspend Driver'),
                              ),
                            ),
                          ],
                        ],
                      ),
                    ],
                  ],
                ),
    );
  }

  Widget _buildInfoCard(String title, List<Widget> children, bool isDark) {
    return Card(
      color: isDark ? AppColors.darkCardBackground : AppColors.lightCardBackground,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
      child: Padding(
        padding: const EdgeInsets.all(16.0),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(title, style: TextStyle(color: isDark ? AppColors.darkOnSurfaceVariant : AppColors.lightOnSurfaceVariant, fontWeight: FontWeight.bold, fontSize: 14)),
            Divider(color: isDark ? AppColors.darkBorder : AppColors.lightBorder, height: 24),
            ...children,
          ],
        ),
      ),
    );
  }

  Widget _buildRow(String label, String value, bool isDark) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 8.0),
      child: Row(
        mainAxisAlignment: MainAxisAlignment.spaceBetween,
        children: [
          Text(label, style: TextStyle(color: isDark ? AppColors.darkOnSurfaceVariant : AppColors.lightOnSurfaceVariant)),
          Text(value, style: TextStyle(color: isDark ? AppColors.darkOnSurface : AppColors.lightOnSurface, fontWeight: FontWeight.w600)),
        ],
      ),
    );
  }
}
