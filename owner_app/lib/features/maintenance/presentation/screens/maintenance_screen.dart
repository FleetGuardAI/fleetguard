import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart';
import '../../../../core/theme/app_colors.dart';
import '../../../../core/widgets/empty_state_widget.dart';
import '../../../../core/widgets/error_state_widget.dart';
import '../../../../core/widgets/glass_card.dart';
import '../../../../features/fleet/data/fleet_repository.dart';
import '../../../../features/fleet/presentation/providers/fleet_provider.dart';
import '../../data/maintenance_repository.dart';
import '../providers/maintenance_provider.dart';

class MaintenanceScreen extends ConsumerStatefulWidget {
  const MaintenanceScreen({super.key});

  @override
  ConsumerState<MaintenanceScreen> createState() => _MaintenanceScreenState();
}

class _MaintenanceScreenState extends ConsumerState<MaintenanceScreen>
    with SingleTickerProviderStateMixin {
  late TabController _tabController;

  @override
  void initState() {
    super.initState();
    _tabController = TabController(length: 4, vsync: this);
  }

  @override
  void dispose() {
    _tabController.dispose();
    super.dispose();
  }

  void _refreshAll() {
    ref.invalidate(maintenanceAnalyticsProvider);
    ref.invalidate(maintenanceRecordsProvider);
    ref.invalidate(maintenanceSchedulesProvider);
    ref.invalidate(breakdownTicketsProvider);
    ref.invalidate(sparePartsInventoryProvider);
  }

  Future<void> _showPreventiveScheduleDialog() async {
    final titleCtrl = TextEditingController();
    final intervalKmCtrl = TextEditingController(text: '10000');
    final intervalDaysCtrl = TextEditingController(text: '90');
    final costCtrl = TextEditingController();
    int? selectedVehicleId;
    String serviceType = 'ROUTINE_SERVICE';
    bool submitting = false;

    final vehicles = ref.read(vehiclesProvider).valueOrNull ??
        await ref.read(fleetRepositoryProvider).getVehicles();
    if (!mounted) return;

    await showDialog(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDialogState) => AlertDialog(
          title: const Text('Create Preventive Schedule'),
          content: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                DropdownButtonFormField<int>(
                  initialValue: selectedVehicleId,
                  decoration: const InputDecoration(
                    labelText: 'Vehicle *',
                    border: OutlineInputBorder(),
                  ),
                  items: vehicles
                      .map((v) => DropdownMenuItem<int>(
                            value: v.id,
                            child: Text(v.licensePlate),
                          ))
                      .toList(),
                  onChanged: (v) => setDialogState(() => selectedVehicleId = v),
                ),
                const SizedBox(height: 12),
                TextField(
                  controller: titleCtrl,
                  decoration: const InputDecoration(
                    labelText: 'Schedule Title *',
                    hintText: 'e.g. 10,000 km Engine Oil & Filter',
                    border: OutlineInputBorder(),
                  ),
                ),
                const SizedBox(height: 12),
                DropdownButtonFormField<String>(
                  initialValue: serviceType,
                  decoration: const InputDecoration(
                    labelText: 'Service Type',
                    border: OutlineInputBorder(),
                  ),
                  items: const [
                    DropdownMenuItem(
                        value: 'ROUTINE_SERVICE', child: Text('Routine Service')),
                    DropdownMenuItem(
                        value: 'PREVENTIVE_INSPECTION',
                        child: Text('Preventive Inspection')),
                    DropdownMenuItem(
                        value: 'OIL_CHANGE', child: Text('Oil & Filter Change')),
                    DropdownMenuItem(
                        value: 'BRAKE_SERVICE',
                        child: Text('Brake System Service')),
                    DropdownMenuItem(
                        value: 'TYRE_REPLACEMENT',
                        child: Text('Tyre / Wheel Service')),
                  ],
                  onChanged: (v) {
                    if (v != null) setDialogState(() => serviceType = v);
                  },
                ),
                const SizedBox(height: 12),
                Row(
                  children: [
                    Expanded(
                      child: TextField(
                        controller: intervalKmCtrl,
                        keyboardType: TextInputType.number,
                        decoration: const InputDecoration(
                          labelText: 'Interval (km)',
                          border: OutlineInputBorder(),
                        ),
                      ),
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      child: TextField(
                        controller: intervalDaysCtrl,
                        keyboardType: TextInputType.number,
                        decoration: const InputDecoration(
                          labelText: 'Interval (days)',
                          border: OutlineInputBorder(),
                        ),
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 12),
                TextField(
                  controller: costCtrl,
                  keyboardType:
                      const TextInputType.numberWithOptions(decimal: true),
                  decoration: const InputDecoration(
                    labelText: 'Estimated Cost (INR)',
                    border: OutlineInputBorder(),
                  ),
                ),
              ],
            ),
          ),
          actions: [
            TextButton(
              onPressed: submitting ? null : () => Navigator.pop(ctx),
              child: const Text('Cancel'),
            ),
            ElevatedButton(
              onPressed: submitting
                  ? null
                  : () async {
                      final title = titleCtrl.text.trim();
                      final km = double.tryParse(intervalKmCtrl.text.trim());
                      final days = int.tryParse(intervalDaysCtrl.text.trim());
                      if (selectedVehicleId == null || title.isEmpty) {
                        ScaffoldMessenger.of(ctx).showSnackBar(
                          const SnackBar(
                            content: Text('Vehicle and title are required.'),
                          ),
                        );
                        return;
                      }
                      if ((km == null || km <= 0) &&
                          (days == null || days <= 0)) {
                        ScaffoldMessenger.of(ctx).showSnackBar(
                          const SnackBar(
                            content: Text(
                                'Provide a positive interval in km or days.'),
                          ),
                        );
                        return;
                      }
                      setDialogState(() => submitting = true);
                      try {
                        await ref
                            .read(ownerMaintenanceRepositoryProvider)
                            .createSchedule({
                          'vehicle_id': selectedVehicleId,
                          'title': title,
                          'service_type': serviceType,
                          if (km != null && km > 0) 'interval_km': km,
                          if (days != null && days > 0) 'interval_days': days,
                          if (double.tryParse(costCtrl.text.trim()) != null)
                            'estimated_cost':
                                double.parse(costCtrl.text.trim()),
                        });
                        _refreshAll();
                        if (ctx.mounted) Navigator.pop(ctx);
                        if (mounted) {
                          ScaffoldMessenger.of(context).showSnackBar(
                            const SnackBar(
                              content: Text('Preventive schedule saved.'),
                              backgroundColor: AppColors.primary,
                            ),
                          );
                        }
                      } catch (e) {
                        setDialogState(() => submitting = false);
                        if (ctx.mounted) {
                          ScaffoldMessenger.of(ctx).showSnackBar(
                            SnackBar(
                              content: Text(
                                  e.toString().replaceFirst('Exception: ', '')),
                              backgroundColor: Colors.red,
                            ),
                          );
                        }
                      }
                    },
              child: submitting
                  ? const SizedBox(
                      width: 16,
                      height: 16,
                      child: CircularProgressIndicator(strokeWidth: 2),
                    )
                  : const Text('Save Schedule'),
            ),
          ],
        ),
      ),
    );
  }

  Future<void> _showAdjustStockDialog(Map<String, dynamic> part) async {
    final qtyCtrl = TextEditingController(text: '1');
    final notesCtrl = TextEditingController();
    String operation = 'PURCHASE';
    String direction = 'ADD';
    bool submitting = false;

    await showDialog(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDialogState) => AlertDialog(
          title: Text('Adjust Stock • ${part['name'] ?? 'Spare Part'}'),
          content: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'SKU: ${part['sku'] ?? '-'} • Current: ${part['current_stock'] ?? 0} ${part['unit'] ?? ''}',
                  style: const TextStyle(fontSize: 12, color: Colors.grey),
                ),
                const SizedBox(height: 12),
                DropdownButtonFormField<String>(
                  initialValue: operation,
                  decoration: const InputDecoration(
                    labelText: 'Operation *',
                    border: OutlineInputBorder(),
                  ),
                  items: const [
                    DropdownMenuItem(
                        value: 'PURCHASE', child: Text('Purchase (+ Stock)')),
                    DropdownMenuItem(
                        value: 'RECEIVE', child: Text('Receive (+ Stock)')),
                    DropdownMenuItem(
                        value: 'RETURN', child: Text('Return (+ Stock)')),
                    DropdownMenuItem(
                        value: 'ISSUE', child: Text('Issue (- Stock)')),
                    DropdownMenuItem(
                        value: 'ADJUSTMENT', child: Text('Manual Adjustment')),
                  ],
                  onChanged: (v) {
                    if (v != null) setDialogState(() => operation = v);
                  },
                ),
                if (operation == 'ADJUSTMENT') ...[
                  const SizedBox(height: 12),
                  SegmentedButton<String>(
                    segments: const [
                      ButtonSegment(value: 'ADD', label: Text('Add (+)')),
                      ButtonSegment(value: 'DEDUCT', label: Text('Deduct (-)')),
                    ],
                    selected: {direction},
                    onSelectionChanged: (s) =>
                        setDialogState(() => direction = s.first),
                  ),
                ],
                const SizedBox(height: 12),
                TextField(
                  controller: qtyCtrl,
                  keyboardType:
                      const TextInputType.numberWithOptions(decimal: true),
                  decoration: const InputDecoration(
                    labelText: 'Quantity *',
                    border: OutlineInputBorder(),
                  ),
                ),
                const SizedBox(height: 12),
                TextField(
                  controller: notesCtrl,
                  decoration: const InputDecoration(
                    labelText: 'Notes / Reference',
                    border: OutlineInputBorder(),
                  ),
                ),
              ],
            ),
          ),
          actions: [
            TextButton(
              onPressed: submitting ? null : () => Navigator.pop(ctx),
              child: const Text('Cancel'),
            ),
            ElevatedButton(
              onPressed: submitting
                  ? null
                  : () async {
                      final qty = double.tryParse(qtyCtrl.text.trim());
                      if (qty == null || qty <= 0) {
                        ScaffoldMessenger.of(ctx).showSnackBar(
                          const SnackBar(
                            content: Text('Quantity must be greater than 0.'),
                          ),
                        );
                        return;
                      }
                      setDialogState(() => submitting = true);
                      try {
                        await ref
                            .read(ownerMaintenanceRepositoryProvider)
                            .adjustPartStock(part['id'] as int, {
                          'operation': operation,
                          'quantity': qty,
                          if (operation == 'ADJUSTMENT') 'direction': direction,
                          if (notesCtrl.text.trim().isNotEmpty)
                            'notes': notesCtrl.text.trim(),
                        });
                        ref.invalidate(sparePartsInventoryProvider);
                        ref.invalidate(maintenanceAnalyticsProvider);
                        if (ctx.mounted) Navigator.pop(ctx);
                        if (mounted) {
                          ScaffoldMessenger.of(context).showSnackBar(
                            const SnackBar(
                              content: Text('Inventory stock updated.'),
                              backgroundColor: AppColors.primary,
                            ),
                          );
                        }
                      } catch (e) {
                        setDialogState(() => submitting = false);
                        if (ctx.mounted) {
                          ScaffoldMessenger.of(ctx).showSnackBar(
                            SnackBar(
                              content: Text('$e'),
                              backgroundColor: Colors.red,
                            ),
                          );
                        }
                      }
                    },
              child: submitting
                  ? const SizedBox(
                      width: 16,
                      height: 16,
                      child: CircularProgressIndicator(strokeWidth: 2),
                    )
                  : const Text('Update Stock'),
            ),
          ],
        ),
      ),
    );
  }

  Future<void> _showScheduleDialog() async {
    final descCtrl = TextEditingController();
    final providerCtrl = TextEditingController();
    final costCtrl = TextEditingController();
    int? selectedVehicleId;
    String serviceType = 'ROUTINE_SERVICE';
    String priority = 'MEDIUM';
    DateTime scheduledDate = DateTime.now().add(const Duration(days: 1));
    bool submitting = false;

    final vehiclesAsync = ref.read(vehiclesProvider);
    final vehicles = vehiclesAsync.valueOrNull ?? [];

    await showDialog(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDialogState) => AlertDialog(
          title: const Text('Schedule Maintenance Service'),
          content: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                DropdownButtonFormField<int>(
                  initialValue: selectedVehicleId,
                  decoration: const InputDecoration(labelText: 'Vehicle *', border: OutlineInputBorder()),
                  items: vehicles
                      .map((v) => DropdownMenuItem<int>(value: v.id, child: Text(v.licensePlate)))
                      .toList(),
                  onChanged: (v) => setDialogState(() => selectedVehicleId = v),
                ),
                const SizedBox(height: 12),
                DropdownButtonFormField<String>(
                  initialValue: serviceType,
                  decoration: const InputDecoration(labelText: 'Service Type', border: OutlineInputBorder()),
                  items: const [
                    DropdownMenuItem(value: 'ROUTINE_SERVICE', child: Text('Routine Service')),
                    DropdownMenuItem(value: 'PREVENTIVE_INSPECTION', child: Text('Preventive Inspection')),
                    DropdownMenuItem(value: 'OIL_CHANGE', child: Text('Oil & Filter Change')),
                    DropdownMenuItem(value: 'BRAKE_SERVICE', child: Text('Brake System Service')),
                    DropdownMenuItem(value: 'TYRE_REPLACEMENT', child: Text('Tyre / Wheel Service')),
                    DropdownMenuItem(value: 'ENGINE_REPAIR', child: Text('Engine / Transmission Repair')),
                    DropdownMenuItem(value: 'EMERGENCY_BREAKDOWN', child: Text('Emergency Breakdown')),
                  ],
                  onChanged: (v) {
                    if (v != null) setDialogState(() => serviceType = v);
                  },
                ),
                const SizedBox(height: 12),
                DropdownButtonFormField<String>(
                  initialValue: priority,
                  decoration: const InputDecoration(labelText: 'Priority', border: OutlineInputBorder()),
                  items: const [
                    DropdownMenuItem(value: 'LOW', child: Text('Low')),
                    DropdownMenuItem(value: 'MEDIUM', child: Text('Medium')),
                    DropdownMenuItem(value: 'HIGH', child: Text('High')),
                    DropdownMenuItem(value: 'CRITICAL', child: Text('Critical')),
                  ],
                  onChanged: (v) {
                    if (v != null) setDialogState(() => priority = v);
                  },
                ),
                const SizedBox(height: 12),
                OutlinedButton.icon(
                  onPressed: () async {
                    final picked = await showDatePicker(
                      context: ctx,
                      initialDate: scheduledDate,
                      firstDate: DateTime(2020),
                      lastDate: DateTime(2030),
                    );
                    if (picked != null) {
                      setDialogState(() => scheduledDate = picked);
                    }
                  },
                  icon: const Icon(Icons.calendar_today),
                  label: Text('Date: ${DateFormat('yyyy-MM-dd').format(scheduledDate)}'),
                ),
                const SizedBox(height: 12),
                TextField(
                  controller: providerCtrl,
                  decoration: const InputDecoration(labelText: 'Workshop / Service Provider', border: OutlineInputBorder()),
                ),
                const SizedBox(height: 12),
                TextField(
                  controller: costCtrl,
                  keyboardType: const TextInputType.numberWithOptions(decimal: true),
                  decoration: const InputDecoration(labelText: 'Estimated Cost (₹)', border: OutlineInputBorder()),
                ),
                const SizedBox(height: 12),
                TextField(
                  controller: descCtrl,
                  maxLines: 2,
                  decoration: const InputDecoration(labelText: 'Description / Notes *', border: OutlineInputBorder()),
                ),
              ],
            ),
          ),
          actions: [
            TextButton(onPressed: submitting ? null : () => Navigator.pop(ctx), child: const Text('Cancel')),
            ElevatedButton(
              onPressed: submitting
                  ? null
                  : () async {
                      if (selectedVehicleId == null || descCtrl.text.trim().isEmpty) return;
                      setDialogState(() => submitting = true);
                      try {
                        await ref.read(ownerMaintenanceRepositoryProvider).createMaintenanceRecord({
                          'vehicle_id': selectedVehicleId,
                          'service_type': serviceType,
                          'category': serviceType == 'EMERGENCY_BREAKDOWN' ? 'EMERGENCY' : 'ROUTINE',
                          'priority': priority,
                          'status': 'SCHEDULED',
                          'scheduled_date': scheduledDate.toUtc().toIso8601String(),
                          'service_provider': providerCtrl.text.trim().isEmpty ? null : providerCtrl.text.trim(),
                          'other_cost': double.tryParse(costCtrl.text.trim()) ?? 0.0,
                          'description': descCtrl.text.trim(),
                        });
                        _refreshAll();
                        if (mounted) {
                          Navigator.pop(ctx);
                          ScaffoldMessenger.of(context).showSnackBar(
                            const SnackBar(content: Text('Service scheduled'), backgroundColor: Colors.green),
                          );
                        }
                      } catch (e) {
                        setDialogState(() => submitting = false);
                        if (mounted) {
                          ScaffoldMessenger.of(context).showSnackBar(
                            SnackBar(content: Text('$e'), backgroundColor: Colors.red),
                          );
                        }
                      }
                    },
              child: submitting
                  ? const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2))
                  : const Text('Schedule'),
            ),
          ],
        ),
      ),
    );
  }

  Future<void> _updateBreakdownFlow(Map<String, dynamic> ticket, {required String action}) async {
    final mechanicCtrl = TextEditingController(text: ticket['assigned_mechanic']?.toString() ?? '');
    final notesCtrl = TextEditingController();
    final costCtrl = TextEditingController();

    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(action == 'JOB'
            ? 'Create Maintenance Job'
            : (action == 'RESOLVE' ? 'Resolve Breakdown' : 'Assign Mechanic')),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            if (action != 'RESOLVE')
              TextField(
                controller: mechanicCtrl,
                decoration: const InputDecoration(labelText: 'Assigned Mechanic / Workshop', border: OutlineInputBorder()),
              ),
            if (action == 'JOB') ...[
              const SizedBox(height: 12),
              TextField(
                controller: costCtrl,
                keyboardType: const TextInputType.numberWithOptions(decimal: true),
                decoration: const InputDecoration(labelText: 'Estimated Cost (₹)', border: OutlineInputBorder()),
              ),
            ],
            const SizedBox(height: 12),
            TextField(
              controller: notesCtrl,
              maxLines: 2,
              decoration: const InputDecoration(labelText: 'Notes', border: OutlineInputBorder()),
            ),
          ],
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          ElevatedButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Confirm')),
        ],
      ),
    );
    if (confirmed != true) return;

    try {
      final repo = ref.read(ownerMaintenanceRepositoryProvider);
      final payload = <String, dynamic>{
        if (mechanicCtrl.text.trim().isNotEmpty) 'assigned_mechanic': mechanicCtrl.text.trim(),
        if (notesCtrl.text.trim().isNotEmpty) 'resolution_notes': notesCtrl.text.trim(),
        if (costCtrl.text.trim().isNotEmpty) 'estimated_cost': double.tryParse(costCtrl.text.trim()),
        if (action == 'ASSIGN') 'status': 'ASSIGNED',
        if (action == 'RESOLVE') 'status': 'RESOLVED',
        if (action == 'JOB') 'create_maintenance_record': true,
      };
      await repo.updateBreakdown(ticket['id'], payload);
      _refreshAll();
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Breakdown updated'), backgroundColor: Colors.green),
        );
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('$e'), backgroundColor: Colors.red));
      }
    }
  }

  Future<void> _completeJobFlow(Map<String, dynamic> record) async {
    final notesCtrl = TextEditingController();
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Complete Maintenance Job'),
        content: TextField(
          controller: notesCtrl,
          maxLines: 3,
          decoration: const InputDecoration(
            labelText: 'Completion Notes & Workshop Remarks',
            border: OutlineInputBorder(),
          ),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          ElevatedButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Complete & Sync Expense')),
        ],
      ),
    );
    if (confirmed != true) return;

    try {
      await ref.read(ownerMaintenanceRepositoryProvider).completeMaintenanceRecord(
        record['id'],
        {
          'completion_notes': notesCtrl.text.trim().isEmpty ? 'Completed via Owner App' : notesCtrl.text.trim(),
          'sync_to_expense': true,
        },
      );
      _refreshAll();
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Service completed and synced'), backgroundColor: Colors.green),
        );
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('$e'), backgroundColor: Colors.red));
      }
    }
  }

  Color _severityColor(String sev) {
    switch (sev.toUpperCase()) {
      case 'CRITICAL':
      case 'HIGH':
        return AppColors.statusRed;
      case 'MEDIUM':
        return AppColors.statusAmber;
      default:
        return AppColors.statusGreen;
    }
  }

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final currencyFormatter = NumberFormat.currency(locale: 'en_IN', symbol: '₹', decimalDigits: 0);

    return Scaffold(
      backgroundColor: isDark ? AppColors.darkBackground : AppColors.lightBackground,
      appBar: AppBar(
        title: Text('Maintenance & Breakdowns', style: TextStyle(color: isDark ? AppColors.darkOnSurface : AppColors.lightOnSurface)),
        backgroundColor: isDark ? AppColors.darkCardBackground : AppColors.lightCardBackground,
        actions: [
          IconButton(icon: const Icon(Icons.refresh), onPressed: _refreshAll),
        ],
        bottom: TabBar(
          controller: _tabController,
          isScrollable: true,
          tabs: const [
            Tab(text: 'Breakdowns'),
            Tab(text: 'Service Logs'),
            Tab(text: 'Preventive Due'),
            Tab(text: 'Spare Parts'),
          ],
        ),
      ),
      body: TabBarView(
        controller: _tabController,
        children: [
          // Tab 1: Breakdowns
          ref.watch(breakdownTicketsProvider).when(
                data: (tickets) {
                  if (tickets.isEmpty) {
                    return const EmptyStateWidget(
                      icon: Icons.check_circle_outline,
                      title: 'No Breakdown Tickets',
                      message: 'All vehicles are operating without reported breakdowns.',
                    );
                  }
                  return RefreshIndicator(
                    onRefresh: () async => _refreshAll(),
                    child: ListView.builder(
                      padding: const EdgeInsets.all(16),
                      itemCount: tickets.length,
                      itemBuilder: (context, idx) {
                        final t = tickets[idx];
                        final status = (t['status'] ?? 'REPORTED').toString().toUpperCase();
                        final severity = (t['severity'] ?? 'MEDIUM').toString().toUpperCase();
                        final isClosed = status == 'RESOLVED' || status == 'CLOSED';
                        return Padding(
                          padding: const EdgeInsets.only(bottom: 12),
                          child: GlassCard(
                            padding: const EdgeInsets.all(16),
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Row(
                                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                                  children: [
                                    Expanded(
                                      child: Text(
                                        t['title']?.toString() ?? 'Breakdown Ticket',
                                        style: TextStyle(
                                          fontWeight: FontWeight.bold,
                                          fontSize: 15,
                                          color: isDark ? AppColors.darkOnSurface : AppColors.lightOnSurface,
                                        ),
                                      ),
                                    ),
                                    Container(
                                      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                                      decoration: BoxDecoration(
                                        color: _severityColor(severity).withValues(alpha: 0.15),
                                        borderRadius: BorderRadius.circular(8),
                                      ),
                                      child: Text(
                                        severity,
                                        style: TextStyle(fontSize: 11, fontWeight: FontWeight.bold, color: _severityColor(severity)),
                                      ),
                                    ),
                                  ],
                                ),
                                const SizedBox(height: 6),
                                Text(
                                  '${t['vehicle_plate'] ?? 'Vehicle #${t['vehicle_id']}'} • Status: $status',
                                  style: TextStyle(fontSize: 12, color: isDark ? AppColors.darkOnSurfaceVariant : AppColors.lightOnSurfaceVariant),
                                ),
                                if (t['description'] != null) ...[
                                  const SizedBox(height: 6),
                                  Text(t['description'].toString(), style: const TextStyle(fontSize: 13)),
                                ],
                                if (!isClosed) ...[
                                  const SizedBox(height: 12),
                                  Wrap(
                                    spacing: 8,
                                    runSpacing: 8,
                                    children: [
                                      OutlinedButton(
                                        onPressed: () => _updateBreakdownFlow(t, action: 'ASSIGN'),
                                        child: const Text('Assign'),
                                      ),
                                      if (t['maintenance_record_id'] == null)
                                        ElevatedButton(
                                          onPressed: () => _updateBreakdownFlow(t, action: 'JOB'),
                                          child: const Text('Create Job'),
                                        ),
                                      ElevatedButton(
                                        style: ElevatedButton.styleFrom(backgroundColor: AppColors.statusGreen, foregroundColor: Colors.white),
                                        onPressed: () => _updateBreakdownFlow(t, action: 'RESOLVE'),
                                        child: const Text('Resolve'),
                                      ),
                                    ],
                                  ),
                                ],
                              ],
                            ),
                          ),
                        );
                      },
                    ),
                  );
                },
                loading: () => const Center(child: CircularProgressIndicator()),
                error: (err, _) => ErrorStateWidget(message: 'Failed to load breakdowns: $err', onRetry: _refreshAll),
              ),

          // Tab 2: Service Logs
          ref.watch(maintenanceRecordsProvider).when(
                data: (records) {
                  final analytics = ref.watch(maintenanceAnalyticsProvider).valueOrNull ?? {};
                  return RefreshIndicator(
                    onRefresh: () async => _refreshAll(),
                    child: ListView(
                      padding: const EdgeInsets.all(16),
                      children: [
                        if (analytics.isNotEmpty)
                          GlassCard(
                            padding: const EdgeInsets.all(16),
                            child: Row(
                              mainAxisAlignment: MainAxisAlignment.spaceAround,
                              children: [
                                _kpi('Total Spend', currencyFormatter.format(analytics['total_spend'] ?? analytics['total_cost'] ?? 0)),
                                _kpi('Open Jobs', '${analytics['open_jobs'] ?? 0}'),
                                _kpi('Completed', '${analytics['completed_jobs'] ?? 0}'),
                              ],
                            ),
                          ),
                        const SizedBox(height: 16),
                        if (records.isEmpty)
                          const EmptyStateWidget(
                            icon: Icons.build_circle_outlined,
                            title: 'No Service Logs',
                            message: 'Schedule preventive or corrective maintenance.',
                          ),
                        ...records.map((rec) {
                          final status = (rec['status'] ?? 'SCHEDULED').toString().toUpperCase();
                          final canComplete = !['COMPLETED', 'CANCELLED'].contains(status);
                          return Padding(
                            padding: const EdgeInsets.only(bottom: 12),
                            child: GlassCard(
                              padding: const EdgeInsets.all(16),
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Row(
                                    mainAxisAlignment: MainAxisAlignment.spaceBetween,
                                    children: [
                                      Expanded(
                                        child: Text(
                                          '${rec['vehicle_plate'] ?? 'Vehicle #${rec['vehicle_id']}'} • ${(rec['service_type'] ?? rec['category'] ?? 'SERVICE').toString().replaceAll('_', ' ')}',
                                          style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 15),
                                        ),
                                      ),
                                      Text(
                                        currencyFormatter.format(rec['cost'] ?? 0),
                                        style: const TextStyle(fontWeight: FontWeight.bold),
                                      ),
                                    ],
                                  ),
                                  const SizedBox(height: 6),
                                  Text(
                                    'Status: $status • Priority: ${rec['priority'] ?? 'MEDIUM'}',
                                    style: TextStyle(fontSize: 12, color: isDark ? AppColors.darkOnSurfaceVariant : AppColors.lightOnSurfaceVariant),
                                  ),
                                  if (rec['description'] != null) ...[
                                    const SizedBox(height: 4),
                                    Text(rec['description'].toString(), style: const TextStyle(fontSize: 13)),
                                  ],
                                  if (canComplete) ...[
                                    const SizedBox(height: 10),
                                    Align(
                                      alignment: Alignment.centerRight,
                                      child: ElevatedButton.icon(
                                        onPressed: () => _completeJobFlow(rec),
                                        icon: const Icon(Icons.check, size: 16),
                                        label: const Text('Complete Job'),
                                      ),
                                    ),
                                  ],
                                ],
                              ),
                            ),
                          );
                        }),
                        const SizedBox(height: 80),
                      ],
                    ),
                  );
                },
                loading: () => const Center(child: CircularProgressIndicator()),
                error: (err, _) => ErrorStateWidget(message: 'Failed to load service logs: $err', onRetry: _refreshAll),
              ),

          // Tab 3: Preventive Due
          ref.watch(maintenanceSchedulesProvider).when(
                data: (schedules) {
                  return RefreshIndicator(
                    onRefresh: () async => _refreshAll(),
                    child: ListView(
                      padding: const EdgeInsets.all(16),
                      children: [
                        Row(
                          children: [
                            Expanded(
                              child: OutlinedButton.icon(
                                onPressed: _showPreventiveScheduleDialog,
                                icon: const Icon(Icons.add_alarm),
                                label: const Text('New Interval'),
                              ),
                            ),
                            const SizedBox(width: 8),
                            Expanded(
                              child: ElevatedButton.icon(
                                onPressed: () async {
                                  try {
                                    final res = await ref
                                        .read(ownerMaintenanceRepositoryProvider)
                                        .evaluateDue();
                                    _refreshAll();
                                    if (mounted) {
                                      ScaffoldMessenger.of(context).showSnackBar(
                                        SnackBar(
                                          content: Text(
                                              'Evaluated schedules: ${res['alerts_created'] ?? 0} alerts created'),
                                        ),
                                      );
                                    }
                                  } catch (e) {
                                    if (mounted) {
                                      ScaffoldMessenger.of(context).showSnackBar(
                                        SnackBar(
                                          content: Text('$e'),
                                          backgroundColor: Colors.red,
                                        ),
                                      );
                                    }
                                  }
                                },
                                icon: const Icon(Icons.schedule_send),
                                label: const Text('Evaluate Due'),
                              ),
                            ),
                          ],
                        ),
                        const SizedBox(height: 16),
                        if (schedules.isEmpty)
                          EmptyStateWidget(
                            icon: Icons.event_available,
                            title: 'No Preventive Schedules',
                            message:
                                'Tap New Interval above to set km or day maintenance reminders.',
                            actionLabel: 'Create Schedule',
                            onAction: _showPreventiveScheduleDialog,
                          ),
                        ...schedules.map((s) {
                          return Padding(
                            padding: const EdgeInsets.only(bottom: 12),
                            child: GlassCard(
                              padding: const EdgeInsets.all(16),
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Text(
                                    '${s['vehicle_plate'] ?? 'Vehicle #${s['vehicle_id']}'} • ${(s['service_type'] ?? 'SERVICE').toString().replaceAll('_', ' ')}',
                                    style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 15),
                                  ),
                                  const SizedBox(height: 6),
                                  Text(
                                    'Interval: ${s['interval_km'] ?? '-'} km / ${s['interval_days'] ?? '-'} days',
                                    style: TextStyle(fontSize: 12, color: isDark ? AppColors.darkOnSurfaceVariant : AppColors.lightOnSurfaceVariant),
                                  ),
                                  if (s['next_due_date'] != null || s['next_due_odometer'] != null)
                                    Padding(
                                      padding: const EdgeInsets.only(top: 4),
                                      child: Text(
                                        'Next Due: ${s['next_due_date']?.toString().split("T").first ?? ''} ${s['next_due_odometer'] != null ? '(${s['next_due_odometer']} km)' : ''}',
                                        style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w600),
                                      ),
                                    ),
                                ],
                              ),
                            ),
                          );
                        }),
                      ],
                    ),
                  );
                },
                loading: () => const Center(child: CircularProgressIndicator()),
                error: (err, _) => ErrorStateWidget(
                    message: 'Failed to load schedules: $err',
                    onRetry: _refreshAll),
              ),

          // Tab 4: Spare Parts Inventory
          ref.watch(sparePartsInventoryProvider).when(
                data: (parts) {
                  if (parts.isEmpty) {
                    return const EmptyStateWidget(
                      icon: Icons.inventory_2_outlined,
                      title: 'No Spare Parts Registered',
                      message:
                          'Add spare parts from the Web Dashboard inventory catalog to manage stock here.',
                    );
                  }
                  return RefreshIndicator(
                    onRefresh: () async => _refreshAll(),
                    child: ListView.builder(
                      padding: const EdgeInsets.fromLTRB(16, 16, 16, 88),
                      itemCount: parts.length,
                      itemBuilder: (ctx, idx) {
                        final p = parts[idx];
                        final stockStatus =
                            (p['stock_status'] ?? 'HEALTHY').toString();
                        final isLow = stockStatus == 'LOW_STOCK' ||
                            stockStatus == 'OUT_OF_STOCK';
                        final badgeColor = stockStatus == 'OUT_OF_STOCK'
                            ? Colors.red
                            : isLow
                                ? Colors.orange
                                : Colors.green;
                        return Padding(
                          padding: const EdgeInsets.only(bottom: 12),
                          child: GlassCard(
                            padding: const EdgeInsets.all(16),
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Row(
                                  children: [
                                    Expanded(
                                      child: Text(
                                        (p['name'] ?? 'Part').toString(),
                                        style: const TextStyle(
                                            fontWeight: FontWeight.bold,
                                            fontSize: 15),
                                      ),
                                    ),
                                    Container(
                                      padding: const EdgeInsets.symmetric(
                                          horizontal: 8, vertical: 3),
                                      decoration: BoxDecoration(
                                        color: badgeColor.withValues(alpha: 0.14),
                                        borderRadius: BorderRadius.circular(8),
                                      ),
                                      child: Text(
                                        stockStatus.replaceAll('_', ' '),
                                        style: TextStyle(
                                            fontSize: 11,
                                            fontWeight: FontWeight.bold,
                                            color: badgeColor),
                                      ),
                                    ),
                                  ],
                                ),
                                const SizedBox(height: 6),
                                Text(
                                  'SKU: ${p['sku'] ?? '-'} • ${p['category'] ?? 'GENERAL'}',
                                  style: TextStyle(
                                    fontSize: 12,
                                    color: isDark
                                        ? AppColors.darkOnSurfaceVariant
                                        : AppColors.lightOnSurfaceVariant,
                                  ),
                                ),
                                const SizedBox(height: 8),
                                Row(
                                  mainAxisAlignment:
                                      MainAxisAlignment.spaceBetween,
                                  children: [
                                    Text(
                                      'Stock: ${p['current_stock'] ?? 0} ${p['unit'] ?? ''} (Min ${p['reorder_level'] ?? p['min_stock'] ?? 0})',
                                      style: TextStyle(
                                        fontWeight: FontWeight.w600,
                                        color: isLow ? badgeColor : null,
                                      ),
                                    ),
                                    Text(
                                      'INR ${NumberFormat('#,##0').format((p['unit_cost'] ?? 0) as num)}/unit',
                                      style: const TextStyle(fontSize: 12),
                                    ),
                                  ],
                                ),
                                const SizedBox(height: 10),
                                Align(
                                  alignment: Alignment.centerRight,
                                  child: OutlinedButton.icon(
                                    onPressed: () => _showAdjustStockDialog(p),
                                    icon: const Icon(Icons.swap_vert, size: 16),
                                    label: const Text('Stock +/-'),
                                  ),
                                ),
                              ],
                            ),
                          ),
                        );
                      },
                    ),
                  );
                },
                loading: () => const Center(child: CircularProgressIndicator()),
                error: (err, _) => ErrorStateWidget(
                  message: 'Failed to load spare parts inventory: $err',
                  onRetry: _refreshAll,
                ),
              ),
        ],
      ),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: _showScheduleDialog,
        backgroundColor: AppColors.primary,
        icon: const Icon(Icons.add, color: Colors.white),
        label: const Text('Schedule Service', style: TextStyle(color: Colors.white)),
      ),
    );
  }

  Widget _kpi(String label, String value) {
    return Column(
      children: [
        Text(value, style: const TextStyle(fontSize: 18, fontWeight: FontWeight.bold)),
        const SizedBox(height: 2),
        Text(label, style: const TextStyle(fontSize: 11, color: Colors.grey)),
      ],
    );
  }
}
