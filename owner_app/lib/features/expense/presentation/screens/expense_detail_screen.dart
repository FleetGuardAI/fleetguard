import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart';
import 'package:url_launcher/url_launcher.dart';
import '../../../../core/theme/app_colors.dart';
import '../providers/expense_provider.dart';
import '../../data/expense_repository.dart';

class ExpenseDetailScreen extends ConsumerStatefulWidget {
  final Map<String, dynamic> expense;

  const ExpenseDetailScreen({super.key, required this.expense});

  @override
  ConsumerState<ExpenseDetailScreen> createState() => _ExpenseDetailScreenState();
}

class _ExpenseDetailScreenState extends ConsumerState<ExpenseDetailScreen> {
  bool _isLoading = false;
  late Map<String, dynamic> _expense;
  List<Map<String, dynamic>> _history = [];

  @override
  void initState() {
    super.initState();
    _expense = Map<String, dynamic>.from(widget.expense);
    _loadDetails();
  }

  Future<void> _loadDetails() async {
    final id = int.tryParse(_expense['id']?.toString() ?? '');
    if (id == null) return;
    try {
      final repo = ref.read(fleetExpenseRepositoryProvider);
      final latest = await repo.getExpense(id);
      final hist = await repo.getExpenseHistory(id);
      if (mounted) {
        setState(() {
          _expense = latest;
          _history = hist;
        });
      }
    } catch (_) {}
  }

  Future<void> _approveFlow() async {
    final amtCtrl = TextEditingController(text: (_expense['amount'] ?? '').toString());
    final notesCtrl = TextEditingController();
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Approve Expense'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            TextField(
              controller: amtCtrl,
              keyboardType: const TextInputType.numberWithOptions(decimal: true),
              decoration: const InputDecoration(labelText: 'Approved Amount (₹)', border: OutlineInputBorder()),
            ),
            const SizedBox(height: 12),
            TextField(
              controller: notesCtrl,
              maxLines: 2,
              decoration: const InputDecoration(labelText: 'Reviewer Notes (Optional)', border: OutlineInputBorder()),
            ),
          ],
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          ElevatedButton(
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('Approve'),
          ),
        ],
      ),
    );
    if (confirmed != true) return;

    setState(() => _isLoading = true);
    try {
      final repo = ref.read(fleetExpenseRepositoryProvider);
      final updated = await repo.approveExpense(
        _expense['id'],
        approvedAmount: double.tryParse(amtCtrl.text.trim()),
        reviewerNotes: notesCtrl.text.trim(),
      );
      ref.invalidate(fleetExpensesProvider);
      ref.invalidate(fleetExpenseAnalyticsProvider);
      if (mounted) {
        setState(() => _expense = updated);
        await _loadDetails();
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Expense approved'), backgroundColor: Colors.green),
        );
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('$e'), backgroundColor: Colors.red));
      }
    } finally {
      if (mounted) setState(() => _isLoading = false);
    }
  }

  Future<void> _reasonDialogFlow({
    required String title,
    required String fieldLabel,
    required String confirmLabel,
    required Future<Map<String, dynamic>> Function(String text) onSubmit,
  }) async {
    final ctrl = TextEditingController();
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDialogState) => AlertDialog(
          title: Text(title),
          content: TextField(
            controller: ctrl,
            maxLines: 3,
            onChanged: (_) => setDialogState(() {}),
            decoration: InputDecoration(labelText: '$fieldLabel *', border: const OutlineInputBorder()),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
            ElevatedButton(
              onPressed: ctrl.text.trim().isEmpty ? null : () => Navigator.pop(ctx, true),
              child: Text(confirmLabel),
            ),
          ],
        ),
      ),
    );
    if (confirmed != true) return;

    setState(() => _isLoading = true);
    try {
      final updated = await onSubmit(ctrl.text.trim());
      ref.invalidate(fleetExpensesProvider);
      ref.invalidate(fleetExpenseAnalyticsProvider);
      if (mounted) {
        setState(() => _expense = updated);
        await _loadDetails();
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('$confirmLabel completed')),
        );
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('$e'), backgroundColor: Colors.red));
      }
    } finally {
      if (mounted) setState(() => _isLoading = false);
    }
  }

  Future<void> _payFlow() async {
    final refCtrl = TextEditingController(text: 'UTR-${DateTime.now().millisecondsSinceEpoch}');
    final notesCtrl = TextEditingController();
    String method = 'BANK_TRANSFER';

    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDialogState) => AlertDialog(
          title: const Text('Record Reimbursement Payment'),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              TextField(
                controller: refCtrl,
                decoration: const InputDecoration(labelText: 'UTR / Transaction Reference *', border: OutlineInputBorder()),
              ),
              const SizedBox(height: 12),
              DropdownButtonFormField<String>(
                initialValue: method,
                decoration: const InputDecoration(labelText: 'Payment Method', border: OutlineInputBorder()),
                items: const [
                  DropdownMenuItem(value: 'BANK_TRANSFER', child: Text('Bank Transfer / NEFT / IMPS')),
                  DropdownMenuItem(value: 'UPI', child: Text('UPI')),
                  DropdownMenuItem(value: 'CASH', child: Text('Cash')),
                  DropdownMenuItem(value: 'WALLET', child: Text('Driver Wallet')),
                ],
                onChanged: (v) {
                  if (v != null) setDialogState(() => method = v);
                },
              ),
              const SizedBox(height: 12),
              TextField(
                controller: notesCtrl,
                decoration: const InputDecoration(labelText: 'Payment Notes (Optional)', border: OutlineInputBorder()),
              ),
            ],
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
            ElevatedButton(
              onPressed: () => Navigator.pop(ctx, true),
              child: const Text('Confirm Payment'),
            ),
          ],
        ),
      ),
    );
    if (confirmed != true || refCtrl.text.trim().isEmpty) return;

    setState(() => _isLoading = true);
    try {
      final repo = ref.read(fleetExpenseRepositoryProvider);
      final updated = await repo.payExpense(
        _expense['id'],
        paymentReference: refCtrl.text.trim(),
        paymentMethod: method,
        paymentNotes: notesCtrl.text.trim(),
      );
      ref.invalidate(fleetExpensesProvider);
      ref.invalidate(fleetExpenseAnalyticsProvider);
      if (mounted) {
        setState(() => _expense = updated);
        await _loadDetails();
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Payment recorded successfully'), backgroundColor: Colors.green),
        );
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('$e'), backgroundColor: Colors.red));
      }
    } finally {
      if (mounted) setState(() => _isLoading = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final currencyFormatter = NumberFormat.currency(locale: 'en_IN', symbol: '₹', decimalDigits: 0);
    final amount = currencyFormatter.format(_expense['amount'] ?? 0);
    final approvedAmt = _expense['approved_amount'] != null ? currencyFormatter.format(_expense['approved_amount']) : null;
    final status = (_expense['status'] ?? 'SUBMITTED').toString().toUpperCase();
    final payStatus = (_expense['payment_status'] ?? 'UNPAID').toString().toUpperCase();
    final receiptUrl = (_expense['receipt_url'] ?? _expense['receipt_reference'])?.toString();
    final canReview = ['SUBMITTED', 'UNDER_REVIEW', 'PENDING', 'CORRECTION_REQUESTED'].contains(status);
    final canPay = status == 'APPROVED' && payStatus != 'PAID';

    return Scaffold(
      backgroundColor: isDark ? AppColors.darkBackground : AppColors.lightBackground,
      appBar: AppBar(
        title: Text(_expense['business_id']?.toString() ?? 'Expense Details'),
        backgroundColor: isDark ? AppColors.darkCardBackground : AppColors.lightCardBackground,
        elevation: 0,
      ),
      body: ListView(
        padding: const EdgeInsets.all(16.0),
        children: [
          _buildInfoCard(isDark, 'Financial Details', [
            _buildRow(isDark, 'Claimed Amount', amount),
            if (approvedAmt != null) _buildRow(isDark, 'Approved Amount', approvedAmt),
            _buildRow(isDark, 'Category', (_expense['category'] ?? 'N/A').toString()),
            _buildRow(isDark, 'Vendor', (_expense['vendor_name'] ?? 'N/A').toString()),
            _buildRow(isDark, 'Status', status),
            _buildRow(isDark, 'Payment Status', payStatus),
            if (_expense['payment_reference'] != null)
              _buildRow(isDark, 'Payment Ref', _expense['payment_reference'].toString()),
            if (_expense['rejection_reason'] != null || _expense['reviewer_notes'] != null)
              _buildRow(isDark, 'Notes / Reason', (_expense['rejection_reason'] ?? _expense['reviewer_notes']).toString()),
          ]),
          const SizedBox(height: 16),
          _buildInfoCard(isDark, 'Fleet Context', [
            _buildRow(isDark, 'Description', (_expense['description'] ?? _expense['title'] ?? 'N/A').toString()),
            _buildRow(isDark, 'Driver', (_expense['driver_name'] ?? _expense['driver_id'] ?? 'N/A').toString()),
            _buildRow(isDark, 'Vehicle', (_expense['vehicle_plate'] ?? _expense['vehicle_id'] ?? 'N/A').toString()),
            _buildRow(isDark, 'Trip ID', _expense['trip_id']?.toString() ?? 'N/A'),
            _buildRow(
              isDark,
              'Date',
              _expense['expense_date'] != null
                  ? DateFormat('MMM dd, yyyy').format(DateTime.tryParse(_expense['expense_date'].toString()) ?? DateTime.now())
                  : 'N/A',
            ),
          ]),
          if (receiptUrl != null && receiptUrl.isNotEmpty) ...[
            const SizedBox(height: 16),
            OutlinedButton.icon(
              onPressed: () async {
                final uri = Uri.tryParse(receiptUrl);
                if (uri != null) {
                  await launchUrl(uri, mode: LaunchMode.externalApplication);
                }
              },
              icon: const Icon(Icons.receipt),
              label: const Text('View Uploaded Receipt'),
            ),
          ],
          const SizedBox(height: 24),
          if (_isLoading)
            const Center(child: CircularProgressIndicator())
          else if (canReview) ...[
            Row(
              children: [
                Expanded(
                  child: ElevatedButton(
                    style: ElevatedButton.styleFrom(
                      backgroundColor: AppColors.statusGreen,
                      padding: const EdgeInsets.symmetric(vertical: 14),
                      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
                    ),
                    onPressed: _approveFlow,
                    child: const Text('Approve', style: TextStyle(color: Colors.white, fontWeight: FontWeight.bold)),
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: ElevatedButton(
                    style: ElevatedButton.styleFrom(
                      backgroundColor: AppColors.statusRed,
                      padding: const EdgeInsets.symmetric(vertical: 14),
                      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
                    ),
                    onPressed: () => _reasonDialogFlow(
                      title: 'Reject Expense Claim',
                      fieldLabel: 'Rejection Reason',
                      confirmLabel: 'Reject',
                      onSubmit: (reason) => ref.read(fleetExpenseRepositoryProvider).rejectExpense(
                            _expense['id'],
                            rejectionReason: reason,
                          ),
                    ),
                    child: const Text('Reject', style: TextStyle(color: Colors.white, fontWeight: FontWeight.bold)),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 10),
            Row(
              children: [
                Expanded(
                  child: OutlinedButton(
                    onPressed: () => _reasonDialogFlow(
                      title: 'Request Correction',
                      fieldLabel: 'Correction Instructions for Driver',
                      confirmLabel: 'Send Request',
                      onSubmit: (notes) => ref.read(fleetExpenseRepositoryProvider).requestCorrection(
                            _expense['id'],
                            correctionNotes: notes,
                          ),
                    ),
                    child: const Text('Request Correction'),
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  child: OutlinedButton(
                    style: OutlinedButton.styleFrom(foregroundColor: AppColors.statusRed),
                    onPressed: () => _reasonDialogFlow(
                      title: 'Cancel Expense Claim',
                      fieldLabel: 'Cancellation Reason',
                      confirmLabel: 'Cancel Claim',
                      onSubmit: (reason) => ref.read(fleetExpenseRepositoryProvider).cancelExpense(
                            _expense['id'],
                            cancellationReason: reason,
                          ),
                    ),
                    child: const Text('Cancel Claim'),
                  ),
                ),
              ],
            ),
          ] else if (canPay) ...[
            SizedBox(
              width: double.infinity,
              child: ElevatedButton.icon(
                style: ElevatedButton.styleFrom(
                  backgroundColor: AppColors.primary,
                  padding: const EdgeInsets.symmetric(vertical: 16),
                  shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
                ),
                onPressed: _payFlow,
                icon: const Icon(Icons.payments, color: Colors.white),
                label: const Text('Record Reimbursement Payment', style: TextStyle(color: Colors.white, fontSize: 16)),
              ),
            ),
          ],
          if (_history.isNotEmpty) ...[
            const SizedBox(height: 24),
            _buildInfoCard(
              isDark,
              'Audit Timeline',
              _history.map((h) {
                final action = (h['action'] ?? h['new_status'] ?? 'UPDATE').toString();
                final actor = (h['actor'] ?? h['performed_by'] ?? 'System').toString();
                final notes = (h['notes'] ?? '').toString();
                return Padding(
                  padding: const EdgeInsets.symmetric(vertical: 6),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text('$action • $actor', style: TextStyle(fontWeight: FontWeight.bold, color: isDark ? Colors.white : Colors.black87, fontSize: 13)),
                      if (notes.isNotEmpty)
                        Text(notes, style: TextStyle(fontSize: 12, color: isDark ? Colors.white70 : Colors.black54)),
                    ],
                  ),
                );
              }).toList(),
            ),
          ],
        ],
      ),
    );
  }

  Widget _buildInfoCard(bool isDark, String title, List<Widget> children) {
    return Card(
      color: isDark ? AppColors.darkSurface : AppColors.lightCardBackground,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
      child: Padding(
        padding: const EdgeInsets.all(16.0),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(title, style: TextStyle(color: isDark ? Colors.white54 : Colors.black54, fontWeight: FontWeight.bold, fontSize: 14)),
            const Divider(height: 24),
            ...children,
          ],
        ),
      ),
    );
  }

  Widget _buildRow(bool isDark, String label, String value) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 6.0),
      child: Row(
        mainAxisAlignment: MainAxisAlignment.spaceBetween,
        children: [
          Text(label, style: TextStyle(color: isDark ? Colors.white70 : Colors.black54)),
          const SizedBox(width: 12),
          Flexible(
            child: Text(
              value,
              textAlign: TextAlign.right,
              style: TextStyle(color: isDark ? Colors.white : Colors.black87, fontWeight: FontWeight.w600),
            ),
          ),
        ],
      ),
    );
  }
}
