import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:image_picker/image_picker.dart';
import '../../../../core/network/api_client.dart';
import '../../../../core/theme/app_colors.dart';
import '../../../../core/widgets/empty_state_widget.dart';
import '../../../../core/widgets/error_state_widget.dart';
import '../../../../core/widgets/skeleton_loader.dart';
import '../../../../core/widgets/vahan_components.dart';
import '../../../fleet/presentation/providers/fleet_provider.dart';
import '../../data/payments_repository.dart';

class PaymentsScreen extends ConsumerStatefulWidget {
  const PaymentsScreen({super.key});

  @override
  ConsumerState<PaymentsScreen> createState() => _PaymentsScreenState();
}

class _PaymentsScreenState extends ConsumerState<PaymentsScreen>
    with SingleTickerProviderStateMixin {
  late TabController _tabCtrl;

  @override
  void initState() {
    super.initState();
    _tabCtrl = TabController(length: 4, vsync: this);
  }

  @override
  void dispose() {
    _tabCtrl.dispose();
    super.dispose();
  }

  void _refreshAll() {
    ref.invalidate(paymentsAnalyticsProvider);
    ref.invalidate(paymentsTransactionsProvider);
    ref.invalidate(payoutsQueueProvider);
    ref.invalidate(driverAdvancesProvider);
    ref.invalidate(paymentVendorsProvider);
  }

  Future<void> _showRecordTransactionDialog() async {
    final drivers = await ref.read(driversProvider.future);
    final vendors = await ref.read(paymentVendorsProvider.future);
    if (!mounted) return;

    String txType = 'CUSTOMER_RECEIPT';
    String method = 'UPI';
    String recipientType = 'OTHER';
    int? driverId;
    int? vendorId;
    final nameCtrl = TextEditingController();
    final amountCtrl = TextEditingController();
    final refCtrl = TextEditingController();
    final formKey = GlobalKey<FormState>();

    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDialogState) => AlertDialog(
          title: const Text('Record Payment / Receipt'),
          content: Form(
            key: formKey,
            child: SingleChildScrollView(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  DropdownButtonFormField<String>(
                    value: txType,
                    decoration:
                        const InputDecoration(labelText: 'Transaction Type'),
                    items: const [
                      DropdownMenuItem(
                        value: 'CUSTOMER_RECEIPT',
                        child: Text('Customer Receipt (Inflow)'),
                      ),
                      DropdownMenuItem(
                        value: 'DRIVER_SETTLEMENT',
                        child: Text('Driver Settlement (Outflow)'),
                      ),
                      DropdownMenuItem(
                        value: 'VENDOR_SETTLEMENT',
                        child: Text('Vendor Settlement (Outflow)'),
                      ),
                    ],
                    onChanged: (v) => setDialogState(() {
                      txType = v ?? 'CUSTOMER_RECEIPT';
                      if (txType == 'DRIVER_SETTLEMENT') {
                        recipientType = 'DRIVER';
                      } else if (txType == 'VENDOR_SETTLEMENT') {
                        recipientType = 'VENDOR';
                      } else {
                        recipientType = 'OTHER';
                      }
                    }),
                  ),
                  const SizedBox(height: 10),
                  if (recipientType == 'DRIVER')
                    DropdownButtonFormField<int?>(
                      value: driverId,
                      decoration: const InputDecoration(labelText: 'Driver *'),
                      items: drivers
                          .map((d) => DropdownMenuItem<int?>(
                                value: d.id,
                                child: Text(d.name),
                              ))
                          .toList(),
                      onChanged: (v) {
                        setDialogState(() {
                          driverId = v;
                          final found = drivers.where((d) => d.id == v).firstOrNull;
                          if (found != null) nameCtrl.text = found.name;
                        });
                      },
                    ),
                  if (recipientType == 'VENDOR')
                    DropdownButtonFormField<int?>(
                      value: vendorId,
                      decoration: const InputDecoration(labelText: 'Vendor *'),
                      items: vendors.whereType<Map>().map((vn) {
                        final id = (vn['id'] as num?)?.toInt();
                        final lbl = vn['display_name']?.toString() ?? 'Vendor';
                        return DropdownMenuItem<int?>(
                          value: id,
                          child: Text(lbl),
                        );
                      }).toList(),
                      onChanged: (v) {
                        setDialogState(() {
                          vendorId = v;
                          final found = vendors
                              .whereType<Map>()
                              .where((x) => (x['id'] as num?)?.toInt() == v)
                              .firstOrNull;
                          if (found != null) {
                            nameCtrl.text =
                                found['display_name']?.toString() ?? '';
                          }
                        });
                      },
                    ),
                  const SizedBox(height: 10),
                  TextFormField(
                    controller: nameCtrl,
                    decoration:
                        const InputDecoration(labelText: 'Party / Customer Name *'),
                    validator: (v) =>
                        (v == null || v.trim().isEmpty) ? 'Required' : null,
                  ),
                  const SizedBox(height: 10),
                  TextFormField(
                    controller: amountCtrl,
                    keyboardType: TextInputType.number,
                    decoration: const InputDecoration(labelText: 'Amount (₹) *'),
                    validator: (v) =>
                        (double.tryParse(v ?? '') ?? 0) <= 0 ? 'Valid amount' : null,
                  ),
                  const SizedBox(height: 10),
                  DropdownButtonFormField<String>(
                    value: method,
                    decoration: const InputDecoration(labelText: 'Payment Method'),
                    items: ['UPI', 'NEFT', 'IMPS', 'RTGS', 'BANK_TRANSFER', 'CASH']
                        .map((m) => DropdownMenuItem(value: m, child: Text(m)))
                        .toList(),
                    onChanged: (v) => setDialogState(() => method = v ?? 'UPI'),
                  ),
                  const SizedBox(height: 10),
                  TextFormField(
                    controller: refCtrl,
                    decoration: const InputDecoration(
                      labelText: 'UTR / Bank Reference (if available)',
                    ),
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
              child: const Text('Record'),
            ),
          ],
        ),
      ),
    );

    if (ok == true) {
      final amt = double.parse(amountCtrl.text.trim());
      try {
        await ref.read(paymentsRepositoryProvider).createTransaction({
          'transaction_type': txType,
          'recipient_type': recipientType,
          'recipient_name': nameCtrl.text.trim(),
          if (driverId != null) 'driver_id': driverId,
          if (vendorId != null) 'vendor_id': vendorId,
          'gross_amount': amt,
          'net_amount': amt,
          'payment_method': method,
          if (refCtrl.text.trim().isNotEmpty)
            'payment_reference': refCtrl.text.trim(),
        });
        _refreshAll();
        if (mounted) {
          ScaffoldMessenger.of(context).showSnackBar(
            const SnackBar(content: Text('Payment transaction recorded')),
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

    nameCtrl.dispose();
    amountCtrl.dispose();
    refCtrl.dispose();
  }

  Future<void> _showCreateAdvanceDialog() async {
    final drivers = await ref.read(driversProvider.future);
    if (!mounted) return;
    int? driverId = drivers.isNotEmpty ? drivers.first.id : null;
    final amountCtrl = TextEditingController();
    final purposeCtrl = TextEditingController(text: 'TRIP_EXPENSES');
    final formKey = GlobalKey<FormState>();

    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Issue Driver Advance'),
        content: Form(
          key: formKey,
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              DropdownButtonFormField<int?>(
                value: driverId,
                decoration: const InputDecoration(labelText: 'Driver *'),
                items: drivers
                    .map((d) => DropdownMenuItem<int?>(
                          value: d.id,
                          child: Text(d.name),
                        ))
                    .toList(),
                onChanged: (v) => driverId = v,
                validator: (v) => v == null ? 'Select driver' : null,
              ),
              const SizedBox(height: 10),
              TextFormField(
                controller: amountCtrl,
                keyboardType: TextInputType.number,
                decoration: const InputDecoration(labelText: 'Advance Amount (₹) *'),
                validator: (v) =>
                    (double.tryParse(v ?? '') ?? 0) <= 0 ? 'Required' : null,
              ),
              const SizedBox(height: 10),
              DropdownButtonFormField<String>(
                value: purposeCtrl.text,
                decoration: const InputDecoration(labelText: 'Purpose'),
                items: ['TRIP_EXPENSES', 'FUEL', 'FOOD_ALLOWANCE', 'TOLL', 'EMERGENCY']
                    .map((p) => DropdownMenuItem(value: p, child: Text(p)))
                    .toList(),
                onChanged: (v) => purposeCtrl.text = v ?? 'TRIP_EXPENSES',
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
            onPressed: () {
              if (formKey.currentState?.validate() ?? false) {
                Navigator.of(ctx).pop(true);
              }
            },
            child: const Text('Issue Advance'),
          ),
        ],
      ),
    );

    if (ok == true && driverId != null) {
      try {
        await ref.read(paymentsRepositoryProvider).createAdvance({
          'driver_id': driverId,
          'amount': double.parse(amountCtrl.text.trim()),
          'purpose': purposeCtrl.text,
          'payment_method': 'UPI',
        });
        _refreshAll();
        if (mounted) {
          ScaffoldMessenger.of(context).showSnackBar(
            const SnackBar(content: Text('Driver advance recorded')),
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
    amountCtrl.dispose();
    purposeCtrl.dispose();
  }

  Future<void> _attachProof(int txId) async {
    final picked = await ImagePicker().pickImage(
      source: ImageSource.gallery,
      imageQuality: 85,
    );
    if (picked == null) return;
    try {
      await ref.read(paymentsRepositoryProvider).uploadProof(txId, picked.path);
      _refreshAll();
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Payment proof attached cleanly')),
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
    final analyticsAsync = ref.watch(paymentsAnalyticsProvider);
    final analytics = analyticsAsync.valueOrNull ?? const <String, dynamic>{};

    return Scaffold(
      appBar: AppBar(
        title: const Text('Payments & Settlements'),
        actions: [
          IconButton(icon: const Icon(Icons.refresh_rounded), onPressed: _refreshAll),
        ],
        bottom: TabBar(
          controller: _tabCtrl,
          isScrollable: true,
          tabAlignment: TabAlignment.start,
          labelColor: AppColors.primary,
          unselectedLabelColor: AppColors.coolGray,
          indicatorColor: AppColors.primary,
          tabs: const [
            Tab(text: 'Transactions'),
            Tab(text: 'Payout Queue'),
            Tab(text: 'Driver Advances'),
            Tab(text: 'Vendors'),
          ],
        ),
      ),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: _tabCtrl.index == 2
            ? _showCreateAdvanceDialog
            : _showRecordTransactionDialog,
        backgroundColor: AppColors.primary,
        foregroundColor: Colors.white,
        icon: const Icon(Icons.add_rounded),
        label: Text(_tabCtrl.index == 2 ? 'Issue Advance' : 'Record Payment'),
      ),
      body: Column(
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 12, 16, 4),
            child: Row(
              children: [
                Expanded(
                  child: VahanKpiTile(
                    label: 'Money Received',
                    value: '₹${analytics['total_received'] ?? analytics['total_inflow'] ?? 0}',
                    icon: Icons.south_west_rounded,
                    accentColor: AppColors.statusGreen,
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: VahanKpiTile(
                    label: 'Payments Disbursed',
                    value: '₹${analytics['total_paid'] ?? analytics['total_outflow'] ?? 0}',
                    icon: Icons.north_east_rounded,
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
                _buildTransactionsTab(),
                _buildPayoutsTab(),
                _buildAdvancesTab(),
                _buildVendorsTab(),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildTransactionsTab() {
    final async = ref.watch(paymentsTransactionsProvider);
    return async.when(
      loading: () => const Padding(
        padding: EdgeInsets.all(16),
        child: SkeletonLoader(height: 220),
      ),
      error: (e, _) =>
          ErrorStateWidget(message: e.toString(), onRetry: _refreshAll),
      data: (rows) {
        if (rows.isEmpty) {
          return const EmptyStateWidget(
            title: 'No payment transactions yet',
            message: 'Tap Record Payment to log customer receipts or vendor payouts.',
            icon: Icons.payments_outlined,
          );
        }
        return ListView.separated(
          padding: const EdgeInsets.fromLTRB(16, 10, 16, 100),
          itemCount: rows.length,
          separatorBuilder: (_, __) => const SizedBox(height: 10),
          itemBuilder: (_, idx) {
            final tx = Map<String, dynamic>.from(rows[idx] as Map);
            final id = (tx['id'] as num?)?.toInt() ?? 0;
            final proofStatus = (tx['proof_status'] ?? '').toString();
            return VahanCard(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    mainAxisAlignment: MainAxisAlignment.spaceBetween,
                    children: [
                      Expanded(
                        child: Text(
                          tx['recipient_name']?.toString() ?? 'Transaction',
                          style: const TextStyle(fontWeight: FontWeight.w700),
                        ),
                      ),
                      Text(
                        '₹${tx['net_amount'] ?? tx['gross_amount'] ?? 0}',
                        style: const TextStyle(
                          fontWeight: FontWeight.w800,
                          color: AppColors.primary,
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 4),
                  Text(
                    '${tx['transaction_type'] ?? ''} • ${tx['payment_method'] ?? ''}',
                    style: Theme.of(context).textTheme.bodySmall,
                  ),
                  const SizedBox(height: 8),
                  Row(
                    mainAxisAlignment: MainAxisAlignment.spaceBetween,
                    children: [
                      VahanStatusBadge.semantic(
                        (tx['status'] ?? 'CREATED').toString(),
                      ),
                      if (proofStatus == 'PENDING_UPLOAD')
                        TextButton.icon(
                          onPressed: () => _attachProof(id),
                          icon: const Icon(Icons.upload_file_rounded, size: 16),
                          label: const Text('Attach Proof'),
                        ),
                    ],
                  ),
                ],
              ),
            );
          },
        );
      },
    );
  }

  Widget _buildPayoutsTab() {
    final async = ref.watch(payoutsQueueProvider);
    return async.when(
      loading: () => const Padding(
        padding: EdgeInsets.all(16),
        child: SkeletonLoader(height: 220),
      ),
      error: (e, _) =>
          ErrorStateWidget(message: e.toString(), onRetry: _refreshAll),
      data: (rows) {
        if (rows.isEmpty) {
          return const EmptyStateWidget(
            title: 'No payout requests',
            message: 'Payout requests pending approval appear here.',
            icon: Icons.approval_outlined,
          );
        }
        return ListView.separated(
          padding: const EdgeInsets.fromLTRB(16, 10, 16, 100),
          itemCount: rows.length,
          separatorBuilder: (_, __) => const SizedBox(height: 10),
          itemBuilder: (_, idx) {
            final p = Map<String, dynamic>.from(rows[idx] as Map);
            final id = (p['id'] as num?)?.toInt() ?? 0;
            final st = (p['status'] ?? 'PENDING').toString().toUpperCase();
            return VahanCard(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    mainAxisAlignment: MainAxisAlignment.spaceBetween,
                    children: [
                      Text(
                        p['recipient_name']?.toString() ?? 'Payout #$id',
                        style: const TextStyle(fontWeight: FontWeight.w700),
                      ),
                      Text(
                        '₹${p['amount'] ?? 0}',
                        style: const TextStyle(fontWeight: FontWeight.w800),
                      ),
                    ],
                  ),
                  const SizedBox(height: 4),
                  VahanStatusBadge.semantic(st),
                  if (st == 'PENDING') ...[
                    const SizedBox(height: 10),
                    Row(
                      children: [
                        Expanded(
                          child: ElevatedButton(
                            onPressed: () async {
                              await ref
                                  .read(paymentsRepositoryProvider)
                                  .approvePayout(id);
                              _refreshAll();
                            },
                            child: const Text('Approve'),
                          ),
                        ),
                        const SizedBox(width: 8),
                        Expanded(
                          child: OutlinedButton(
                            onPressed: () async {
                              final reason = await showVahanReasonDialog(
                                context,
                                title: 'Reject Payout Request',
                                label: 'Reason *',
                              );
                              if (reason == null) return;
                              await ref
                                  .read(paymentsRepositoryProvider)
                                  .rejectPayout(id, reason);
                              _refreshAll();
                            },
                            child: const Text('Reject',
                                style: TextStyle(color: AppColors.error)),
                          ),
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
    );
  }

  Widget _buildAdvancesTab() {
    final async = ref.watch(driverAdvancesProvider);
    return async.when(
      loading: () => const Padding(
        padding: EdgeInsets.all(16),
        child: SkeletonLoader(height: 220),
      ),
      error: (e, _) =>
          ErrorStateWidget(message: e.toString(), onRetry: _refreshAll),
      data: (rows) {
        if (rows.isEmpty) {
          return const EmptyStateWidget(
            title: 'No driver advances',
            message: 'Tap Issue Advance to disburse cash/UPI to a driver.',
            icon: Icons.account_balance_wallet_outlined,
          );
        }
        return ListView.separated(
          padding: const EdgeInsets.fromLTRB(16, 10, 16, 100),
          itemCount: rows.length,
          separatorBuilder: (_, __) => const SizedBox(height: 10),
          itemBuilder: (_, idx) {
            final a = Map<String, dynamic>.from(rows[idx] as Map);
            final id = (a['id'] as num?)?.toInt() ?? 0;
            final rem = (a['remaining_balance'] as num?)?.toDouble() ?? 0.0;
            final st = (a['status'] ?? 'ISSUED').toString().toUpperCase();
            return VahanCard(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    mainAxisAlignment: MainAxisAlignment.spaceBetween,
                    children: [
                      Text(
                        a['driver_name']?.toString() ?? 'Driver #${a['driver_id']}',
                        style: const TextStyle(fontWeight: FontWeight.w700),
                      ),
                      Text(
                        'Issued: ₹${a['disbursed_amount'] ?? a['amount'] ?? 0}',
                        style: const TextStyle(fontWeight: FontWeight.w700),
                      ),
                    ],
                  ),
                  const SizedBox(height: 4),
                  Text(
                    'Remaining Balance: ₹${rem.toStringAsFixed(2)} • ${a['purpose'] ?? ''}',
                    style: Theme.of(context).textTheme.bodySmall,
                  ),
                  const SizedBox(height: 8),
                  Row(
                    mainAxisAlignment: MainAxisAlignment.spaceBetween,
                    children: [
                      VahanStatusBadge.semantic(st),
                      if (rem > 0 && st != 'SETTLED')
                        OutlinedButton(
                          onPressed: () async {
                            await ref
                                .read(paymentsRepositoryProvider)
                                .settleAdvance(id, rem, notes: 'Settled by owner');
                            _refreshAll();
                          },
                          child: const Text('Settle Full'),
                        ),
                    ],
                  ),
                ],
              ),
            );
          },
        );
      },
    );
  }

  Widget _buildVendorsTab() {
    final async = ref.watch(paymentVendorsProvider);
    return async.when(
      loading: () => const Padding(
        padding: EdgeInsets.all(16),
        child: SkeletonLoader(height: 220),
      ),
      error: (e, _) =>
          ErrorStateWidget(message: e.toString(), onRetry: _refreshAll),
      data: (rows) {
        if (rows.isEmpty) {
          return const EmptyStateWidget(
            title: 'No vendors registered',
            message: 'Register fuel stations, workshops & suppliers.',
            icon: Icons.storefront_outlined,
          );
        }
        return ListView.separated(
          padding: const EdgeInsets.fromLTRB(16, 10, 16, 100),
          itemCount: rows.length,
          separatorBuilder: (_, __) => const SizedBox(height: 10),
          itemBuilder: (_, idx) {
            final vn = Map<String, dynamic>.from(rows[idx] as Map);
            return VahanCard(
              child: Row(
                children: [
                  const Icon(Icons.store_mall_directory_outlined,
                      color: AppColors.primary),
                  const SizedBox(width: 12),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          vn['display_name']?.toString() ?? 'Vendor',
                          style: const TextStyle(fontWeight: FontWeight.w700),
                        ),
                        Text(
                          '${vn['category'] ?? ''} • ${vn['phone'] ?? ''}',
                          style: Theme.of(context).textTheme.bodySmall,
                        ),
                      ],
                    ),
                  ),
                  VahanStatusBadge.semantic(
                    (vn['kyc_status'] ?? 'PENDING').toString(),
                  ),
                ],
              ),
            );
          },
        );
      },
    );
  }
}
