import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart';
import '../../../../core/config/theme/app_colors.dart';
import '../../../../core/widgets/vahan_widgets.dart';
import '../../data/wallet_repository.dart';
import '../providers/wallet_provider.dart';

class WalletScreen extends ConsumerWidget {
  const WalletScreen({super.key});

  void _showAdvanceDialog(BuildContext context, WidgetRef ref) {
    final amountController = TextEditingController();
    final reasonController = TextEditingController();
    bool isSubmitting = false;

    showDialog(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setState) {
          return AlertDialog(
            title: const Text('Request Salary Advance'),
            content: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                const Text('Enter the advance amount requested for approval from your fleet manager:'),
                const SizedBox(height: 12),
                TextField(
                  controller: amountController,
                  keyboardType: TextInputType.number,
                  decoration: const InputDecoration(labelText: 'Amount (₹)', prefixIcon: Icon(Icons.currency_rupee)),
                ),
                const SizedBox(height: 12),
                TextField(
                  controller: reasonController,
                  decoration: const InputDecoration(labelText: 'Reason (Optional)'),
                ),
              ],
            ),
            actions: [
              TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Cancel')),
              ElevatedButton(
                onPressed: isSubmitting
                    ? null
                    : () async {
                        final amount = double.tryParse(amountController.text.trim());
                        if (amount == null || amount <= 0) {
                          ScaffoldMessenger.of(context).showSnackBar(
                            const SnackBar(content: Text('Please enter a valid positive amount')),
                          );
                          return;
                        }
                        setState(() => isSubmitting = true);
                        try {
                          await ref.read(walletRepositoryProvider).requestAdvance(
                                amount: amount,
                                reason: reasonController.text.trim().isNotEmpty ? reasonController.text.trim() : null,
                              );
                          if (ctx.mounted) Navigator.pop(ctx);
                          if (context.mounted) {
                            ScaffoldMessenger.of(context).showSnackBar(
                              const SnackBar(
                                content: Text('Advance request submitted for manager approval.'),
                                backgroundColor: AppColors.success,
                              ),
                            );
                            ref.invalidate(walletSummaryProvider);
                          }
                        } catch (e) {
                          if (context.mounted) {
                            ScaffoldMessenger.of(context).showSnackBar(
                              SnackBar(content: Text('Request failed: $e'), backgroundColor: AppColors.error),
                            );
                          }
                        } finally {
                          if (ctx.mounted) setState(() => isSubmitting = false);
                        }
                      },
                child: isSubmitting
                    ? const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white))
                    : const Text('Submit Request'),
              ),
            ],
          );
        },
      ),
    );
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final walletAsync = ref.watch(walletSummaryProvider);

    return Scaffold(
      appBar: VahanAppHeader(
        title: 'Driver Wallet',
        subtitle: 'Earnings, advances & settlements',
        actions: [
          IconButton(
            icon: const Icon(Icons.refresh_rounded),
            onPressed: () => ref.invalidate(walletSummaryProvider),
          ),
        ],
      ),
      body: walletAsync.when(
        loading: () => const LoadingState(message: 'Loading wallet & ledger...'),
        error: (err, _) => ErrorState(
          message: err.toString().replaceFirst('Exception: ', ''),
          onRetry: () => ref.invalidate(walletSummaryProvider),
        ),
        data: (walletData) {
          final balance = ((walletData['balance'] ?? 0) as num).toDouble();
          final totalSalary = ((walletData['total_salary'] ?? 0) as num).toDouble();
          final totalAdvances = ((walletData['total_advances'] ?? 0) as num).toDouble();
          final totalIncentives = ((walletData['total_incentives'] ?? 0) as num).toDouble();
          final activeAdvance = ((walletData['active_advance_balance'] ?? 0) as num).toDouble();
          final pendingReimbursements = ((walletData['pending_reimbursements'] ?? 0) as num).toDouble();
          final List transactions = (walletData['recent_transactions'] is List) ? walletData['recent_transactions'] as List : [];
          final currencyFormat = NumberFormat.currency(locale: 'en_IN', symbol: '₹', decimalDigits: 0);

          return RefreshIndicator(
            onRefresh: () async => ref.invalidate(walletSummaryProvider),
            child: ListView(
              padding: const EdgeInsets.fromLTRB(16, 12, 16, 28),
              children: [
                InformationCard(
                  gradient: AppColors.heroCardGradient,
                  margin: const EdgeInsets.only(bottom: 14),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const Text('Available Wallet Balance', style: TextStyle(color: Colors.white70, fontSize: 13.5)),
                      const SizedBox(height: 6),
                      Text(
                        currencyFormat.format(balance),
                        style: const TextStyle(color: Colors.white, fontSize: 32, fontWeight: FontWeight.w800),
                      ),
                      const SizedBox(height: 16),
                      ElevatedButton.icon(
                        style: ElevatedButton.styleFrom(
                          backgroundColor: Colors.white,
                          foregroundColor: AppColors.primaryDark,
                          minimumSize: const Size(double.infinity, 46),
                        ),
                        onPressed: () => _showAdvanceDialog(context, ref),
                        icon: const Icon(Icons.request_quote_rounded),
                        label: const Text('Request Advance'),
                      ),
                    ],
                  ),
                ),
                if (activeAdvance > 0 || pendingReimbursements > 0)
                  InformationCard(
                    margin: const EdgeInsets.only(bottom: 14),
                    borderColor: AppColors.warning.withValues(alpha: 0.4),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        if (activeAdvance > 0)
                          Text(
                            'Active Advance Balance: ${currencyFormat.format(activeAdvance)} (settles against approved claims)',
                            style: const TextStyle(fontSize: 12.5, fontWeight: FontWeight.w700, color: AppColors.ink),
                          ),
                        if (pendingReimbursements > 0)
                          Padding(
                            padding: EdgeInsets.only(top: activeAdvance > 0 ? 6 : 0),
                            child: Text(
                              'Pending Reimbursements: ${currencyFormat.format(pendingReimbursements)}',
                              style: const TextStyle(fontSize: 12.5, fontWeight: FontWeight.w700, color: AppColors.primaryDark),
                            ),
                          ),
                      ],
                    ),
                  ),
                Row(
                  children: [
                    Expanded(child: _StatCard(label: 'Salary', value: currencyFormat.format(totalSalary), color: AppColors.info)),
                    const SizedBox(width: 8),
                    Expanded(child: _StatCard(label: 'Advances', value: currencyFormat.format(totalAdvances), color: AppColors.warning)),
                    const SizedBox(width: 8),
                    Expanded(child: _StatCard(label: 'Incentives', value: currencyFormat.format(totalIncentives), color: AppColors.success)),
                  ],
                ),
                const SizedBox(height: 18),
                const Text('Recent Transactions', style: TextStyle(fontSize: 16, fontWeight: FontWeight.w800, color: AppColors.ink)),
                const SizedBox(height: 10),
                if (transactions.isEmpty)
                  const EmptyState(
                    icon: Icons.account_balance_wallet_outlined,
                    title: 'No Transactions Yet',
                    subtitle: 'Salary payouts, trip incentives, and approved expense reimbursements will appear here.',
                  )
                else
                  ...transactions.whereType<Map>().map((tx) {
                    final amount = ((tx['amount'] ?? 0) as num).toDouble();
                    final type = tx['transaction_type']?.toString() ?? 'TRANSACTION';
                    final status = tx['status']?.toString() ?? 'PENDING';
                    final dateStr = tx['created_at']?.toString();
                    final parsed = dateStr != null ? DateTime.tryParse(dateStr)?.toLocal() : null;
                    final formattedDate = parsed != null ? DateFormat('dd MMM yyyy • hh:mm a').format(parsed) : 'Recent';
                    final isDebit = type == 'ADVANCE' || type == 'DEDUCTION';
                    final proof = (tx['proof_url'] ?? tx['receipt_url'])?.toString();

                    return InformationCard(
                      margin: const EdgeInsets.only(bottom: 10),
                      onTap: proof != null && proof.isNotEmpty
                          ? () => VahanBottomSheet.show(
                                context,
                                title: 'Payment Proof',
                                child: ImagePreview(source: proof, height: 240),
                              )
                          : null,
                      child: Row(
                        children: [
                          Container(
                            padding: const EdgeInsets.all(10),
                            decoration: BoxDecoration(
                              color: (isDebit ? AppColors.warning : AppColors.primary).withValues(alpha: 0.14),
                              borderRadius: BorderRadius.circular(12),
                            ),
                            child: Icon(
                              isDebit ? Icons.arrow_upward_rounded : Icons.arrow_downward_rounded,
                              color: isDebit ? AppColors.warning : AppColors.primaryDark,
                            ),
                          ),
                          const SizedBox(width: 12),
                          Expanded(
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Text(
                                  tx['description']?.toString() ?? type,
                                  style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 14),
                                ),
                                const SizedBox(height: 2),
                                Text(formattedDate, style: const TextStyle(fontSize: 12, color: AppColors.coolGray)),
                              ],
                            ),
                          ),
                          Column(
                            crossAxisAlignment: CrossAxisAlignment.end,
                            children: [
                              Text(
                                '${isDebit ? '-' : '+'}${currencyFormat.format(amount)}',
                                style: TextStyle(
                                  fontWeight: FontWeight.w800,
                                  fontSize: 15,
                                  color: isDebit ? AppColors.warning : AppColors.primaryDark,
                                ),
                              ),
                              const SizedBox(height: 4),
                              StatusBadge.fromStatus(status, compact: true),
                            ],
                          ),
                        ],
                      ),
                    );
                  }),
              ],
            ),
          );
        },
      ),
    );
  }
}

class _StatCard extends StatelessWidget {
  const _StatCard({required this.label, required this.value, required this.color});
  final String label;
  final String value;
  final Color color;

  @override
  Widget build(BuildContext context) {
    return InformationCard(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 12),
      child: Column(
        children: [
          Text(label, style: const TextStyle(fontSize: 11.5, color: AppColors.coolGray)),
          const SizedBox(height: 4),
          Text(value, maxLines: 1, overflow: TextOverflow.ellipsis, style: TextStyle(fontSize: 14.5, fontWeight: FontWeight.w800, color: color)),
        ],
      ),
    );
  }
}
