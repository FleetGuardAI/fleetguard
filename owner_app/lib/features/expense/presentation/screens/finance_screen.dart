import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart';
import 'package:fl_chart/fl_chart.dart';
import '../../../../core/theme/app_colors.dart';
import '../providers/expense_provider.dart';
import 'expense_detail_screen.dart';
import 'add_expense_screen.dart';
import 'package:fleetguard_owner/l10n/app_localizations.dart';
import '../../../../core/widgets/empty_state_widget.dart';
import '../../../../core/widgets/error_state_widget.dart';
import '../../../../core/widgets/skeleton_loader.dart';
import '../../../../core/widgets/glass_card.dart';

class FinanceScreen extends ConsumerStatefulWidget {
  final bool embedded;
  const FinanceScreen({super.key, this.embedded = false});

  @override
  ConsumerState<FinanceScreen> createState() => _FinanceScreenState();
}

class _FinanceScreenState extends ConsumerState<FinanceScreen> {
  final TextEditingController _searchCtrl = TextEditingController();
  String _searchQuery = '';
  DateTimeRange? _dateRange;

  @override
  void dispose() {
    _searchCtrl.dispose();
    super.dispose();
  }

  static const List<String> _statusFilters = [
    'ALL',
    'SUBMITTED',
    'UNDER_REVIEW',
    'CORRECTION_REQUESTED',
    'APPROVED',
    'REJECTED',
    'PAID',
  ];

  static const List<String> _categoryFilters = [
    'ALL',
    'FUEL',
    'MAINTENANCE',
    'TOLL',
    'PARKING',
    'FOOD',
    'REPAIR',
    'MISCELLANEOUS',
  ];

  (double total, double fuel, double maint, double other) _extractAnalytics(Map<String, dynamic> analytics) {
    double toNum(dynamic v) {
      if (v is num) return v.toDouble();
      return double.tryParse(v?.toString() ?? '') ?? 0.0;
    }

    final total = toNum(analytics['total_claimed'] ?? analytics['total']);
    double fuel = toNum(analytics['fuel']);
    double maint = toNum(analytics['maintenance']);
    double other = toNum(analytics['other']);

    final byCategory = analytics['category_breakdown'] ?? analytics['by_category'];
    if (byCategory is List && (fuel == 0 && maint == 0 && other == 0)) {
      for (final item in byCategory) {
        if (item is Map) {
          final cat = (item['category'] ?? '').toString().toUpperCase();
          final amt = toNum(item['total_amount'] ?? item['amount']);
          if (cat == 'FUEL') {
            fuel += amt;
          } else if (cat == 'MAINTENANCE' || cat == 'REPAIR' || cat == 'TYRE') {
            maint += amt;
          } else {
            other += amt;
          }
        }
      }
    } else if (byCategory is Map && (fuel == 0 && maint == 0 && other == 0)) {
      byCategory.forEach((k, v) {
        final cat = k.toString().toUpperCase();
        final amt = toNum(v);
        if (cat == 'FUEL') {
          fuel += amt;
        } else if (cat == 'MAINTENANCE' || cat == 'REPAIR') {
          maint += amt;
        } else {
          other += amt;
        }
      });
    }

    final computedTotal = total > 0 ? total : (fuel + maint + other);
    return (computedTotal, fuel, maint, other);
  }

  Color _statusColor(String status) {
    switch (status.toUpperCase()) {
      case 'APPROVED':
      case 'PAID':
        return AppColors.statusGreen;
      case 'REJECTED':
      case 'CANCELLED':
        return AppColors.statusRed;
      case 'CORRECTION_REQUESTED':
        return Colors.deepOrange;
      case 'UNDER_REVIEW':
      case 'SUBMITTED':
      case 'PENDING':
      default:
        return AppColors.statusAmber;
    }
  }

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final loc = AppLocalizations.of(context)!;
    final expensesAsync = ref.watch(fleetExpensesProvider);
    final analyticsAsync = ref.watch(fleetExpenseAnalyticsProvider);
    final selectedStatus = ref.watch(expenseStatusFilterProvider);
    final selectedCategory = ref.watch(expenseCategoryFilterProvider);
    final currencyFormatter = NumberFormat.currency(locale: 'en_IN', symbol: '₹', decimalDigits: 0);

    final body = expensesAsync.when(
        data: (expenses) {
          return RefreshIndicator(
            onRefresh: () async {
              ref.invalidate(fleetExpensesProvider);
              ref.invalidate(fleetExpenseAnalyticsProvider);
              ref.invalidate(fleetWalletTransactionsProvider);
            },
            child: ListView(
              padding: const EdgeInsets.all(16.0),
              children: [
                analyticsAsync.when(
                  data: (analytics) {
                    final (totalAmount, fuelAmount, maintenanceAmount, otherAmount) = _extractAnalytics(analytics);

                    return _buildTotalExpenseCard(
                      context,
                      currencyFormatter.format(totalAmount),
                      currencyFormatter.format(fuelAmount),
                      currencyFormatter.format(maintenanceAmount),
                      currencyFormatter.format(otherAmount),
                      totalAmount,
                      fuelAmount,
                      maintenanceAmount,
                      otherAmount,
                    );
                  },
                  loading: () => const SkeletonLoader(height: 250, borderRadius: 24),
                  error: (err, stack) => ErrorStateWidget(
                    message: 'Failed to load analytics.',
                    onRetry: () => ref.refresh(fleetExpenseAnalyticsProvider),
                  ),
                ),
                const SizedBox(height: 20),

                Row(
                  children: [
                    Expanded(
                      child: TextField(
                        controller: _searchCtrl,
                        onChanged: (v) =>
                            setState(() => _searchQuery = v.trim().toLowerCase()),
                        decoration: InputDecoration(
                          hintText: 'Search vehicle, driver, notes...',
                          prefixIcon: const Icon(Icons.search, size: 20),
                          suffixIcon: _searchQuery.isNotEmpty
                              ? IconButton(
                                  icon: const Icon(Icons.close, size: 18),
                                  onPressed: () {
                                    _searchCtrl.clear();
                                    setState(() => _searchQuery = '');
                                  },
                                )
                              : null,
                          contentPadding: const EdgeInsets.symmetric(
                              horizontal: 12, vertical: 10),
                        ),
                      ),
                    ),
                    const SizedBox(width: 8),
                    OutlinedButton.icon(
                      onPressed: () async {
                        final picked = await showDateRangePicker(
                          context: context,
                          firstDate: DateTime(2022),
                          lastDate: DateTime.now().add(const Duration(days: 1)),
                          initialDateRange: _dateRange,
                        );
                        if (picked != null) {
                          setState(() => _dateRange = picked);
                        }
                      },
                      icon: Icon(
                        _dateRange != null
                            ? Icons.date_range
                            : Icons.calendar_today_outlined,
                        size: 16,
                      ),
                      label: Text(
                        _dateRange == null
                            ? 'Dates'
                            : '${DateFormat('MM/dd').format(_dateRange!.start)}-${DateFormat('MM/dd').format(_dateRange!.end)}',
                        style: const TextStyle(fontSize: 12),
                      ),
                    ),
                    if (_dateRange != null)
                      IconButton(
                        icon: const Icon(Icons.clear, size: 18),
                        tooltip: 'Clear Date Filter',
                        onPressed: () => setState(() => _dateRange = null),
                      ),
                  ],
                ),
                const SizedBox(height: 12),

                // Status filter bar
                SingleChildScrollView(
                  scrollDirection: Axis.horizontal,
                  child: Row(
                    children: _statusFilters.map((st) {
                      final active = selectedStatus == st;
                      return Padding(
                        padding: const EdgeInsets.only(right: 8),
                        child: ChoiceChip(
                          label: Text(st.replaceAll('_', ' '), style: const TextStyle(fontSize: 12)),
                          selected: active,
                          onSelected: (_) {
                            ref.read(expenseStatusFilterProvider.notifier).state = st;
                          },
                        ),
                      );
                    }).toList(),
                  ),
                ),
                const SizedBox(height: 8),

                // Category filter row
                Row(
                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                  children: [
                    Text(
                      'Expense Claims',
                      style: TextStyle(
                        fontSize: 18,
                        fontWeight: FontWeight.bold,
                        color: isDark ? AppColors.darkOnSurface : AppColors.lightOnSurface,
                      ),
                    ),
                    DropdownButton<String>(
                      value: selectedCategory,
                      underline: const SizedBox.shrink(),
                      items: _categoryFilters
                          .map((c) => DropdownMenuItem(value: c, child: Text(c, style: const TextStyle(fontSize: 12))))
                          .toList(),
                      onChanged: (val) {
                        if (val != null) {
                          ref.read(expenseCategoryFilterProvider.notifier).state = val;
                        }
                      },
                    ),
                  ],
                ),
                const SizedBox(height: 12),

                Builder(builder: (context) {
                  final filteredExpenses = expenses.where((exp) {
                    if (_searchQuery.isNotEmpty) {
                      final hay = [
                        exp['description'],
                        exp['title'],
                        exp['driver_name'],
                        exp['vehicle_plate'],
                        exp['category'],
                      ].where((e) => e != null).join(' ').toLowerCase();
                      if (!hay.contains(_searchQuery)) return false;
                    }
                    if (_dateRange != null) {
                      final rawDt =
                          (exp['expense_date'] ?? exp['created_at'])?.toString();
                      final parsed =
                          rawDt != null ? DateTime.tryParse(rawDt)?.toLocal() : null;
                      if (parsed != null) {
                        final start = DateTime(
                          _dateRange!.start.year,
                          _dateRange!.start.month,
                          _dateRange!.start.day,
                        );
                        final end = DateTime(
                          _dateRange!.end.year,
                          _dateRange!.end.month,
                          _dateRange!.end.day,
                          23,
                          59,
                          59,
                        );
                        if (parsed.isBefore(start) || parsed.isAfter(end)) {
                          return false;
                        }
                      }
                    }
                    return true;
                  }).toList();

                  if (filteredExpenses.isEmpty) {
                    return const EmptyStateWidget(
                      icon: Icons.receipt_long,
                      title: 'No Expenses Found',
                      message: 'No expenses match the selected filters.',
                    );
                  }

                  return Column(
                    children: filteredExpenses.map((exp) {
                      final dateStr =
                          (exp['expense_date'] ?? exp['created_at'])?.toString();
                      final date = dateStr != null
                          ? DateTime.tryParse(dateStr)?.toLocal() ?? DateTime.now()
                          : DateTime.now();
                      final formattedDate =
                          DateFormat('MMM dd, hh:mm a').format(date);
                      final cat =
                          (exp['category'] ?? 'MISCELLANEOUS').toString().toUpperCase();
                      final status =
                          (exp['status'] ?? 'SUBMITTED').toString().toUpperCase();
                      final payStatus =
                          (exp['payment_status'] ?? '').toString().toUpperCase();
                      final displayStatus = payStatus == 'PAID' ? 'PAID' : status;
                      final subtitleParts = [
                        formattedDate,
                        if (exp['driver_name'] != null) exp['driver_name'].toString(),
                        if (exp['vehicle_plate'] != null) exp['vehicle_plate'].toString(),
                      ];

                      return Padding(
                        padding: const EdgeInsets.only(bottom: 12.0),
                        child: InkWell(
                          onTap: () {
                            Navigator.push(
                                context,
                                MaterialPageRoute(
                                    builder: (_) =>
                                        ExpenseDetailScreen(expense: exp)));
                          },
                          child: _buildExpenseItem(
                            context,
                            '$cat — ${exp['description'] ?? exp['title'] ?? 'Claim'}',
                            currencyFormatter.format(exp['amount'] ?? 0),
                            cat == 'FUEL'
                                ? Icons.local_gas_station
                                : (cat == 'REPAIR' || cat == 'MAINTENANCE'
                                    ? Icons.build
                                    : Icons.receipt_long),
                            subtitleParts.join(' • '),
                            statusLabel: displayStatus.replaceAll('_', ' '),
                            statusColor: _statusColor(displayStatus),
                          ),
                        ),
                      );
                    }).toList(),
                  );
                }),

                const SizedBox(height: 32),
                Text(
                  'Driver Payments & Advances',
                  style: TextStyle(fontSize: 18, fontWeight: FontWeight.bold, color: isDark ? AppColors.darkOnSurface : AppColors.lightOnSurface),
                ),
                const SizedBox(height: 16),
                Consumer(
                  builder: (context, ref, child) {
                    final walletAsync = ref.watch(fleetWalletTransactionsProvider);
                    return walletAsync.when(
                      data: (transactions) {
                        if (transactions.isEmpty) {
                          return const EmptyStateWidget(
                            icon: Icons.account_balance_wallet,
                            title: 'No Payments Recorded',
                            message: 'No driver payments or advances found.',
                          );
                        }
                        return Column(
                          children: transactions.map((tx) {
                            final dateStr = tx['created_at'];
                            final date = dateStr != null ? DateTime.tryParse(dateStr.toString())?.toLocal() ?? DateTime.now() : DateTime.now();
                            final formattedDate = DateFormat('MMM dd, hh:mm a').format(date);

                            IconData icon = Icons.payment;
                            if (tx['transaction_type'] == 'SALARY') icon = Icons.account_balance_wallet;
                            if (tx['transaction_type'] == 'ADVANCE') icon = Icons.request_quote;

                            return Padding(
                              padding: const EdgeInsets.only(bottom: 12.0),
                              child: _buildExpenseItem(
                                context,
                                '${tx['driver_name'] ?? 'Unknown Driver'} — ${tx['transaction_type']}',
                                currencyFormatter.format(tx['amount'] ?? 0),
                                icon,
                                '$formattedDate • ${tx['status']}',
                              ),
                            );
                          }).toList(),
                        );
                      },
                      loading: () => ListView.separated(
                        shrinkWrap: true,
                        physics: const NeverScrollableScrollPhysics(),
                        itemCount: 3,
                        separatorBuilder: (_, __) => const SizedBox(height: 12),
                        itemBuilder: (_, __) => const SkeletonLoader(height: 80, borderRadius: 16),
                      ),
                      error: (err, stack) => ErrorStateWidget(
                        message: 'Failed to load payments.',
                        onRetry: () => ref.refresh(fleetWalletTransactionsProvider),
                      ),
                    );
                  },
                ),
                const SizedBox(height: 80),
              ],
            ),
          );
        },
        loading: () => ListView.separated(
          padding: const EdgeInsets.all(16.0),
          itemCount: 4,
          separatorBuilder: (_, __) => const SizedBox(height: 12),
          itemBuilder: (_, __) => const SkeletonLoader(height: 80, borderRadius: 16),
        ),
        error: (err, stack) => ErrorStateWidget(
          message: 'Failed to load expenses.',
          onRetry: () => ref.refresh(fleetExpensesProvider),
        ),
      );

    if (widget.embedded) {
      return Container(
        color: isDark ? AppColors.darkBackground : AppColors.lightBackground,
        child: body,
      );
    }

    return Scaffold(
      backgroundColor: isDark ? AppColors.darkBackground : AppColors.lightBackground,
      appBar: AppBar(
        title: Text(loc.finance, style: TextStyle(color: isDark ? AppColors.darkOnSurface : AppColors.lightOnSurface)),
        backgroundColor: isDark ? AppColors.darkCardBackground : AppColors.lightCardBackground,
        actions: [
          IconButton(
            icon: const Icon(Icons.refresh),
            onPressed: () {
              ref.invalidate(fleetExpensesProvider);
              ref.invalidate(fleetExpenseAnalyticsProvider);
              ref.invalidate(fleetWalletTransactionsProvider);
            },
          ),
        ],
      ),
      body: body,
      floatingActionButton: FloatingActionButton.extended(
        onPressed: () {
          Navigator.push(context, MaterialPageRoute(builder: (_) => const AddExpenseScreen()));
        },
        icon: const Icon(Icons.add_a_photo, color: Colors.white),
        label: const Text('Add Expense', style: TextStyle(color: Colors.white, fontWeight: FontWeight.bold)),
        backgroundColor: AppColors.primary,
      ),
    );
  }

  Widget _buildTotalExpenseCard(
    BuildContext context,
    String total,
    String fuel,
    String maintenance,
    String other,
    double totalAmt,
    double fuelAmt,
    double maintAmt,
    double otherAmt,
  ) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    return GlassCard(
      padding: const EdgeInsets.all(24),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text('Total Fleet Expenses', style: TextStyle(color: isDark ? AppColors.darkOnSurfaceVariant : AppColors.lightOnSurfaceVariant, fontSize: 16)),
          const SizedBox(height: 8),
          Text(total, style: TextStyle(color: isDark ? AppColors.darkOnSurface : AppColors.lightOnSurface, fontSize: 36, fontWeight: FontWeight.bold)),
          const SizedBox(height: 24),
          if (totalAmt > 0)
            SizedBox(
              height: 120,
              child: Row(
                children: [
                  Expanded(
                    child: PieChart(
                      PieChartData(
                        sectionsSpace: 2,
                        centerSpaceRadius: 20,
                        sections: [
                          if (fuelAmt > 0) PieChartSectionData(value: fuelAmt, color: AppColors.statusAmber, radius: 25, showTitle: false),
                          if (maintAmt > 0) PieChartSectionData(value: maintAmt, color: AppColors.primary, radius: 25, showTitle: false),
                          if (otherAmt > 0) PieChartSectionData(value: otherAmt, color: AppColors.statusGreen, radius: 25, showTitle: false),
                        ],
                      ),
                    ),
                  ),
                  Expanded(
                    flex: 2,
                    child: Column(
                      mainAxisAlignment: MainAxisAlignment.center,
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        _BreakdownItem(label: 'Fuel', amount: fuel, color: AppColors.statusAmber),
                        const SizedBox(height: 8),
                        _BreakdownItem(label: 'Maintenance', amount: maintenance, color: AppColors.primary),
                        const SizedBox(height: 8),
                        _BreakdownItem(label: 'Other', amount: other, color: AppColors.statusGreen),
                      ],
                    ),
                  )
                ],
              ),
            )
        ],
      ),
    );
  }

  Widget _buildExpenseItem(
    BuildContext context,
    String title,
    String amount,
    IconData icon,
    String subtitle, {
    String? statusLabel,
    Color? statusColor,
  }) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    return GlassCard(
      padding: const EdgeInsets.all(16),
      child: Row(
        children: [
          CircleAvatar(
            backgroundColor: AppColors.primary.withValues(alpha: 0.1),
            child: Icon(icon, color: AppColors.primary),
          ),
          const SizedBox(width: 16),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(title, style: TextStyle(fontWeight: FontWeight.w600, color: isDark ? AppColors.darkOnSurface : AppColors.lightOnSurface)),
                const SizedBox(height: 2),
                Text(subtitle, style: TextStyle(fontSize: 12, color: isDark ? AppColors.darkOnSurfaceVariant : AppColors.lightOnSurfaceVariant)),
                if (statusLabel != null && statusColor != null) ...[
                  const SizedBox(height: 6),
                  Container(
                    padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
                    decoration: BoxDecoration(
                      color: statusColor.withValues(alpha: 0.14),
                      borderRadius: BorderRadius.circular(8),
                    ),
                    child: Text(
                      statusLabel,
                      style: TextStyle(fontSize: 10, fontWeight: FontWeight.bold, color: statusColor),
                    ),
                  ),
                ],
              ],
            ),
          ),
          Text(amount, style: TextStyle(fontWeight: FontWeight.bold, fontSize: 16, color: isDark ? AppColors.darkOnSurface : AppColors.lightOnSurface)),
        ],
      ),
    );
  }
}

class _BreakdownItem extends StatelessWidget {
  final String label;
  final String amount;
  final Color color;

  const _BreakdownItem({required this.label, required this.amount, required this.color});

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    return Row(
      children: [
        Container(width: 12, height: 12, decoration: BoxDecoration(color: color, shape: BoxShape.circle)),
        const SizedBox(width: 8),
        Expanded(child: Text(label, style: TextStyle(color: isDark ? AppColors.darkOnSurfaceVariant : AppColors.lightOnSurfaceVariant, fontSize: 12))),
        Text(amount, style: TextStyle(color: isDark ? AppColors.darkOnSurface : AppColors.lightOnSurface, fontWeight: FontWeight.bold, fontSize: 14)),
      ],
    );
  }
}
