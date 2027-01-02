import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:intl/intl.dart';

import '../../../../core/config/theme/app_colors.dart';
import '../../../../core/widgets/image_preview.dart';
import '../../../../l10n/driver_strings.dart';
import '../../../../theme/sc1_theme.dart';
import '../../../dashboard/presentation/providers/dashboard_providers.dart';
import '../../../wallet/presentation/providers/wallet_provider.dart';
import '../providers/expense_provider.dart';

/// Bucket classification for the 2-Bucket Monthly Hisaab.
enum ExpenseBucket { driverPay, vehicleSpend }

/// Classifies an expense record into [ExpenseBucket.driverPay] or
/// [ExpenseBucket.vehicleSpend] using case-insensitive keyword matching.
ExpenseBucket classifyExpenseBucket(Map<String, dynamic> record) {
  final haystack = [
    record['category']?.toString() ?? '',
    record['title']?.toString() ?? '',
    record['expense_type']?.toString() ?? '',
    record['transaction_type']?.toString() ?? '',
  ].join(' ').toLowerCase();

  const driverPayKeywords = [
    'salary',
    'bhatta',
    'food',
    'allowance',
    'advance',
    'personal',
    'driver',
    'incentive',
    'payroll',
  ];

  for (final kw in driverPayKeywords) {
    if (haystack.contains(kw)) {
      return ExpenseBucket.driverPay;
    }
  }
  return ExpenseBucket.vehicleSpend;
}

/// Cleans empty `(GST: )` / `(GST: N/A)` fragments and extra whitespace from titles.
String cleanExpenseTitle(String raw, String fallback) {
  final cleaned = raw
      .replaceAll(RegExp(r'\(\s*GST\s*:\s*(N/?A|-)?\s*\)', caseSensitive: false), '')
      .replaceAll(RegExp(r'\s+'), ' ')
      .trim();
  if (cleaned.isEmpty) return fallback;
  return cleaned;
}

/// Formats rupee amounts using Indian digit grouping and omits `.00` for whole rupees.
String formatRupeeIndian(num value) {
  final rounded = value.toDouble();
  final isWhole = (rounded - rounded.roundToDouble()).abs() < 0.005;
  if (isWhole) {
    return '₹${formatIndianNumber(rounded.round())}';
  }
  final isNegative = rounded < 0;
  final absVal = rounded.abs();
  final wholePart = absVal.floor();
  final decimals = absVal.toStringAsFixed(2).split('.').last;
  return '${isNegative ? '-' : ''}₹${formatIndianNumber(wholePart)}.$decimals';
}

class ExpenseListScreen extends ConsumerStatefulWidget {
  const ExpenseListScreen({
    super.key,
    this.initialMonth,
  });

  final DateTime? initialMonth;

  @override
  ConsumerState<ExpenseListScreen> createState() => _ExpenseListScreenState();
}

class _ExpenseListScreenState extends ConsumerState<ExpenseListScreen> {
  String _selectedStatusFilter = 'ALL';
  ExpenseBucket? _selectedBucket;
  late DateTime _selectedMonth;

  @override
  void initState() {
    super.initState();
    final base = widget.initialMonth ?? DateTime.now();
    _selectedMonth = DateTime(base.year, base.month);
  }

  DateTime get _currentMonth {
    final now = DateTime.now();
    return DateTime(now.year, now.month);
  }

  bool get _canGoNextMonth =>
      _selectedMonth.year < _currentMonth.year ||
      (_selectedMonth.year == _currentMonth.year &&
          _selectedMonth.month < _currentMonth.month);

  void _shiftMonth(int delta) {
    setState(() {
      _selectedMonth = DateTime(_selectedMonth.year, _selectedMonth.month + delta);
    });
  }

  DateTime _parseRecordDate(Map<String, dynamic> record) {
    final dateStr = record['expense_date'] ??
        record['created_at'] ??
        record['transaction_date'] ??
        record['date'];
    if (dateStr != null) {
      try {
        return DateTime.parse(dateStr.toString()).toLocal();
      } catch (_) {}
    }
    return DateTime.now();
  }

  bool _isInSelectedMonth(Map<String, dynamic> record) {
    final d = _parseRecordDate(record);
    return d.year == _selectedMonth.year && d.month == _selectedMonth.month;
  }

  double _recordAmount(Map<String, dynamic> record) {
    final raw = record['amount'] ?? record['approved_amount'] ?? 0;
    return double.tryParse(raw.toString()) ?? 0.0;
  }

  String _normalizedStatus(Map<String, dynamic> record) {
    final s = (record['status'] ?? 'SUBMITTED').toString().toUpperCase();
    if (record['is_offline'] == true || s == 'QUEUED_OFFLINE') {
      return 'PENDING_REVIEW';
    }
    if (s == 'APPROVED' || s == 'PAID' || s == 'SETTLED' || s == 'COMPLETED') {
      return 'APPROVED';
    }
    if (s == 'REJECTED') {
      return 'REJECTED';
    }
    return 'PENDING_REVIEW';
  }

  /// Combines expenses from `driverExpensesProvider` with any dated salary/advance/incentive
  /// payouts from `walletSummaryProvider` for the selected month without double-counting.
  List<Map<String, dynamic>> _mergeRecords(
    List<Map<String, dynamic>> expenses,
    Map<String, dynamic>? walletData,
  ) {
    final combined = <Map<String, dynamic>>[...expenses];
    final seenIds = <String>{
      for (final e in expenses)
        if (e['id'] != null) 'exp_${e['id']}',
      for (final e in expenses)
        if (e['business_id'] != null) 'biz_${e['business_id']}',
    };

    final txList = walletData?['recent_transactions'];
    if (txList is List) {
      for (final raw in txList) {
        if (raw is! Map) continue;
        final tx = Map<String, dynamic>.from(raw);
        final txType = (tx['type'] ?? tx['transaction_type'] ?? '')
            .toString()
            .toLowerCase();
        if (!(txType.contains('salary') ||
            txType.contains('advance') ||
            txType.contains('incentive') ||
            txType.contains('bhatta'))) {
          continue;
        }
        final txId = tx['id']?.toString() ?? '';
        if (txId.isNotEmpty && seenIds.contains('tx_$txId')) continue;
        seenIds.add('tx_$txId');
        combined.add({
          'id': 'wallet_$txId',
          'business_id': tx['reference_id'] ?? tx['business_id'] ?? 'PAY-$txId',
          'category': txType.contains('salary')
              ? 'SALARY'
              : (txType.contains('advance') ? 'ADVANCE' : 'ALLOWANCE'),
          'title': tx['description'] ??
              tx['title'] ??
              (txType.contains('salary') ? 'Monthly Salary' : 'Driver Payout'),
          'amount': tx['amount'] ?? 0,
          'status': (tx['status'] ?? 'PAID').toString().toUpperCase(),
          'expense_date': tx['created_at'] ?? tx['date'] ?? tx['transaction_date'],
          'is_wallet_entry': true,
        });
      }
    }

    combined.sort((a, b) => _parseRecordDate(b).compareTo(_parseRecordDate(a)));
    return combined;
  }

  _BucketTotals _computeTotals(List<Map<String, dynamic>> monthRecords) {
    double driverPaid = 0, driverPending = 0;
    double vehiclePaid = 0, vehiclePending = 0;
    double totalPending = 0, totalRejected = 0;

    for (final rec in monthRecords) {
      final bucket = classifyExpenseBucket(rec);
      final status = _normalizedStatus(rec);
      final amt = _recordAmount(rec);

      if (status == 'APPROVED') {
        final effective =
            double.tryParse(rec['approved_amount']?.toString() ?? '') ?? amt;
        if (bucket == ExpenseBucket.driverPay) {
          driverPaid += effective;
        } else {
          vehiclePaid += effective;
        }
      } else if (status == 'PENDING_REVIEW') {
        totalPending += amt;
        if (bucket == ExpenseBucket.driverPay) {
          driverPending += amt;
        } else {
          vehiclePending += amt;
        }
      } else if (status == 'REJECTED') {
        totalRejected += amt;
      }
    }

    return _BucketTotals(
      driverPaid: driverPaid,
      driverPending: driverPending,
      vehiclePaid: vehiclePaid,
      vehiclePending: vehiclePending,
      totalPending: totalPending,
      totalRejected: totalRejected,
    );
  }

  Future<void> _refreshAll() async {
    ref.invalidate(driverExpensesProvider);
    ref.invalidate(walletSummaryProvider);
  }

  @override
  Widget build(BuildContext context) {
    final expensesAsync = ref.watch(driverExpensesProvider);
    final walletData = ref.watch(walletSummaryProvider).valueOrNull;
    final profile = ref.watch(driverProfileProvider).valueOrNull;
    final isHi = ref.watch(driverLocaleProvider) == DriverLocale.hi;

    final rawName = (profile?['name'] ?? '').toString().trim();
    final firstName = extractFirstName(rawName, fallback: 'Driver');
    final subtitle = isHi
        ? 'SC1 Driver • नमस्ते, $firstName'
        : 'SC1 Driver • $firstName';

    final topInset = MediaQuery.paddingOf(context).top;
    const double headerContentHeight = 86;
    const double overlapAmount = 24;
    final double headerTotalHeight = topInset + headerContentHeight;

    final monthLabel = DateFormat('MMM yyyy').format(_selectedMonth);

    return AnnotatedRegion<SystemUiOverlayStyle>(
      value: SC1Theme.darkHeaderOverlay,
      child: Scaffold(
        backgroundColor: SC1Colors.warmPaper,
        floatingActionButton: FloatingActionButton.extended(
          key: const ValueKey('btn_add_expense_fab'),
          onPressed: () async {
            await context.push('/expense/create');
            ref.invalidate(driverExpensesProvider);
          },
          backgroundColor: SC1Colors.graphite,
          foregroundColor: Colors.white,
          elevation: 3,
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(12),
          ),
          icon: const Icon(Icons.add_a_photo_outlined, size: 19),
          label: Text(
            isHi ? 'खर्चा जोड़ें' : 'Add Expense',
            style: SC1Typography.ui(
              fontSize: 13.5,
              fontWeight: FontWeight.w600,
              color: Colors.white,
            ),
          ),
        ),
        body: expensesAsync.when(
          loading: () => Column(
            children: [
              _buildHeader(
                topInset: topInset,
                totalHeight: headerTotalHeight,
                isHi: isHi,
                subtitle: subtitle,
                monthLabel: monthLabel,
              ),
              const Expanded(
                child: Center(
                  child: CircularProgressIndicator(
                    strokeWidth: 2.2,
                    color: SC1Colors.graphite,
                  ),
                ),
              ),
            ],
          ),
          error: (err, _) => Column(
            children: [
              _buildHeader(
                topInset: topInset,
                totalHeight: headerTotalHeight,
                isHi: isHi,
                subtitle: subtitle,
                monthLabel: monthLabel,
              ),
              Expanded(
                child: Center(
                  child: Padding(
                    padding: const EdgeInsets.all(24.0),
                    child: Column(
                      mainAxisAlignment: MainAxisAlignment.center,
                      children: [
                        const Icon(
                          Icons.error_outline,
                          size: 48,
                          color: AppColors.error,
                        ),
                        const SizedBox(height: 12),
                        Text(
                          isHi
                              ? 'खर्चे लोड नहीं हो पाए'
                              : 'Failed to load expenses',
                          style: SC1Typography.ui(
                            fontWeight: FontWeight.w700,
                            fontSize: 16,
                          ),
                        ),
                        const SizedBox(height: 6),
                        Text(
                          err.toString().replaceFirst('Exception: ', ''),
                          textAlign: TextAlign.center,
                          style: SC1Typography.ui(
                            fontSize: 13,
                            color: SC1Colors.textMuted,
                          ),
                        ),
                        const SizedBox(height: 16),
                        ElevatedButton.icon(
                          onPressed: _refreshAll,
                          icon: const Icon(Icons.refresh, size: 18),
                          label: Text(isHi ? 'फिर से कोशिश करें' : 'Retry'),
                          style: ElevatedButton.styleFrom(
                            backgroundColor: SC1Colors.graphite,
                            foregroundColor: Colors.white,
                            shape: RoundedRectangleBorder(
                              borderRadius: BorderRadius.circular(10),
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
              ),
            ],
          ),
          data: (expenses) {
            final allRecords = _mergeRecords(expenses, walletData);
            final monthRecords =
                allRecords.where(_isInSelectedMonth).toList(growable: false);
            final totals = _computeTotals(monthRecords);

            final bucketFiltered = _selectedBucket == null
                ? monthRecords
                : monthRecords
                    .where((r) => classifyExpenseBucket(r) == _selectedBucket)
                    .toList(growable: false);

            final countAll = bucketFiltered.length;
            final countPending = bucketFiltered
                .where((r) => _normalizedStatus(r) == 'PENDING_REVIEW')
                .length;
            final countApproved = bucketFiltered
                .where((r) => _normalizedStatus(r) == 'APPROVED')
                .length;
            final countRejected = bucketFiltered
                .where((r) => _normalizedStatus(r) == 'REJECTED')
                .length;

            final visibleRecords = _selectedStatusFilter == 'ALL'
                ? bucketFiltered
                : bucketFiltered
                    .where((r) => _normalizedStatus(r) == _selectedStatusFilter)
                    .toList(growable: false);

            return RefreshIndicator(
              color: SC1Colors.graphite,
              onRefresh: _refreshAll,
              child: ListView(
                physics: const AlwaysScrollableScrollPhysics(),
                padding: const EdgeInsets.only(bottom: 88),
                children: [
                  // A + B: Matte Graphite Header overlapped by Monthly Hisaab Card
                  Stack(
                    clipBehavior: Clip.none,
                    children: [
                      _buildHeader(
                        topInset: topInset,
                        totalHeight: headerTotalHeight,
                        isHi: isHi,
                        subtitle: subtitle,
                        monthLabel: monthLabel,
                      ),
                      Padding(
                        padding: EdgeInsets.only(
                          top: headerTotalHeight - overlapAmount,
                          left: 16,
                          right: 16,
                        ),
                        child: _buildMonthlyHisaabCard(
                          isHi: isHi,
                          totals: totals,
                        ),
                      ),
                    ],
                  ),

                  const SizedBox(height: 14),

                  // C. Status Filter Chips Row (with live counts)
                  _buildFilterChips(
                    isHi: isHi,
                    allCount: countAll,
                    pendingCount: countPending,
                    approvedCount: countApproved,
                    rejectedCount: countRejected,
                  ),

                  const SizedBox(height: 12),

                  // D. Cleaned-Up Expense Ledger Cards
                  if (visibleRecords.isEmpty)
                    Padding(
                      padding: const EdgeInsets.symmetric(
                        horizontal: 24,
                        vertical: 40,
                      ),
                      child: Column(
                        children: [
                          const Icon(
                            Icons.receipt_long_outlined,
                            size: 52,
                            color: SC1Colors.textInactiveNav,
                          ),
                          const SizedBox(height: 12),
                          Text(
                            isHi
                                ? '$monthLabel में कोई खर्चा नहीं मिला'
                                : 'No records found for $monthLabel',
                            textAlign: TextAlign.center,
                            style: SC1Typography.ui(
                              fontSize: 15,
                              fontWeight: FontWeight.w600,
                              color: SC1Colors.textPrimary,
                            ),
                          ),
                          const SizedBox(height: 6),
                          Text(
                            isHi
                                ? 'नया बिल जोड़ने के लिए नीचे "खर्चा जोड़ें" दबाएं।'
                                : 'Tap "Add Expense" below to submit a claim with receipt.',
                            textAlign: TextAlign.center,
                            style: SC1Typography.ui(
                              fontSize: 13,
                              color: SC1Colors.textMuted,
                            ),
                          ),
                        ],
                      ),
                    )
                  else
                    for (final exp in visibleRecords)
                      Padding(
                        padding: const EdgeInsets.fromLTRB(16, 0, 16, 12),
                        child: _buildExpenseCard(context, exp, isHi),
                      ),
                ],
              ),
            );
          },
        ),
      ),
    );
  }

  Widget _buildHeader({
    required double topInset,
    required double totalHeight,
    required bool isHi,
    required String subtitle,
    required String monthLabel,
  }) {
    return Container(
      height: totalHeight,
      width: double.infinity,
      color: SC1Colors.graphite,
      padding: EdgeInsets.fromLTRB(16, topInset + 8, 16, 22),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.center,
        children: [
          Expanded(
            child: Column(
              mainAxisAlignment: MainAxisAlignment.center,
              crossAxisAlignment: CrossAxisAlignment.start,
              mainAxisSize: MainAxisSize.min,
              children: [
                Text(
                  isHi ? 'खर्चे और हिसाब' : 'My Expenses',
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: SC1Typography.ui(
                    fontSize: 20,
                    fontWeight: FontWeight.w700,
                    color: Colors.white,
                    height: 1.15,
                  ),
                ),
                const SizedBox(height: 3),
                Text(
                  subtitle,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: SC1Typography.ui(
                    fontSize: 12,
                    color: SC1Colors.textMutedOnDark,
                    height: 1.2,
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(width: 8),

          // Month Switcher Pill
          Container(
            height: 34,
            decoration: BoxDecoration(
              color: SC1Colors.graphiteSurface,
              borderRadius: BorderRadius.circular(8),
              border: Border.all(color: SC1Colors.graphiteBorder, width: 1),
            ),
            child: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                InkWell(
                  key: const ValueKey('btn_month_prev'),
                  onTap: () => _shiftMonth(-1),
                  borderRadius: const BorderRadius.horizontal(
                    left: Radius.circular(7),
                  ),
                  child: const Padding(
                    padding: EdgeInsets.symmetric(horizontal: 6, vertical: 6),
                    child: Icon(
                      Icons.chevron_left_rounded,
                      size: 18,
                      color: Colors.white,
                    ),
                  ),
                ),
                Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 4),
                  child: Text(
                    monthLabel,
                    key: const ValueKey('txt_selected_month'),
                    style: SC1Typography.ui(
                      fontSize: 12.5,
                      fontWeight: FontWeight.w600,
                      color: Colors.white,
                    ),
                  ),
                ),
                InkWell(
                  key: const ValueKey('btn_month_next'),
                  onTap: _canGoNextMonth ? () => _shiftMonth(1) : null,
                  borderRadius: const BorderRadius.horizontal(
                    right: Radius.circular(7),
                  ),
                  child: Padding(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 6,
                      vertical: 6,
                    ),
                    child: Icon(
                      Icons.chevron_right_rounded,
                      size: 18,
                      color: _canGoNextMonth
                          ? Colors.white
                          : SC1Colors.textMutedOnDark.withValues(alpha: 0.4),
                    ),
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildMonthlyHisaabCard({
    required bool isHi,
    required _BucketTotals totals,
  }) {
    final isDriverSelected = _selectedBucket == ExpenseBucket.driverPay;
    final isVehicleSelected = _selectedBucket == ExpenseBucket.vehicleSpend;

    return Container(
      decoration: SC1Theme.cardDecoration,
      child: ClipRRect(
        borderRadius: BorderRadius.circular(15),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            // Card Header
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 12, 16, 10),
              child: Row(
                children: [
                  Expanded(
                    child: Text(
                      isHi ? 'महीने का हिसाब' : 'Monthly Hisaab',
                      style: SC1Typography.ui(
                        fontSize: 14,
                        fontWeight: FontWeight.w700,
                        color: SC1Colors.textPrimary,
                      ),
                    ),
                  ),
                  if (_selectedBucket != null)
                    InkWell(
                      onTap: () => setState(() => _selectedBucket = null),
                      child: Text(
                        isHi ? 'सभी दिखाएं' : 'Show all',
                        style: SC1Typography.ui(
                          fontSize: 11.5,
                          fontWeight: FontWeight.w600,
                          color: SC1Colors.textMuted,
                        ),
                      ),
                    ),
                ],
              ),
            ),
            const Divider(height: 1, thickness: 1, color: SC1Colors.divider),

            // 2-Column Split (Interactive Filter Buckets)
            IntrinsicHeight(
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Expanded(
                    child: _buildBucketColumn(
                      key: const ValueKey('bucket_driver_pay'),
                      selected: isDriverSelected,
                      title: isHi ? 'मेरा पैसा' : 'Driver Pay',
                      subtitle:
                          isHi ? '(सैलरी और भत्ता)' : '(Salary & Bhatta)',
                      paidAmount: totals.driverPaid,
                      pendingAmount: totals.driverPending,
                      isHi: isHi,
                      onTap: () {
                        setState(() {
                          _selectedBucket =
                              isDriverSelected ? null : ExpenseBucket.driverPay;
                        });
                      },
                    ),
                  ),
                  const VerticalDivider(
                    width: 1,
                    thickness: 1,
                    color: SC1Colors.divider,
                  ),
                  Expanded(
                    child: _buildBucketColumn(
                      key: const ValueKey('bucket_vehicle_spend'),
                      selected: isVehicleSelected,
                      title: isHi ? 'गाड़ी का खर्च' : 'Vehicle Spend',
                      subtitle:
                          isHi ? '(डीजल, रिपेयर, सफाई)' : '(Diesel, Repair)',
                      paidAmount: totals.vehiclePaid,
                      pendingAmount: totals.vehiclePending,
                      isHi: isHi,
                      onTap: () {
                        setState(() {
                          _selectedBucket = isVehicleSelected
                              ? null
                              : ExpenseBucket.vehicleSpend;
                        });
                      },
                    ),
                  ),
                ],
              ),
            ),

            // Bottom Summary Strip
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
              decoration: const BoxDecoration(
                color: SC1Colors.ownerBannerBg,
                border: Border(
                  top: BorderSide(
                    color: SC1Colors.ownerBannerBorder,
                    width: 1,
                  ),
                ),
              ),
              child: Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  Flexible(
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Container(
                          width: 7,
                          height: 7,
                          decoration: const BoxDecoration(
                            color: SC1Colors.amberPlate,
                            shape: BoxShape.circle,
                          ),
                        ),
                        const SizedBox(width: 6),
                        Flexible(
                          child: Text.rich(
                            TextSpan(
                              text: isHi ? 'पेंडिंग: ' : 'Pending: ',
                              style: SC1Typography.ui(
                                fontSize: 12,
                                fontWeight: FontWeight.w500,
                                color: SC1Colors.textBody,
                              ),
                              children: [
                                TextSpan(
                                  text: formatRupeeIndian(totals.totalPending),
                                  style: SC1Typography.mono(
                                    fontSize: 12,
                                    fontWeight: FontWeight.w700,
                                    color: SC1Colors.textPrimary,
                                  ),
                                ),
                              ],
                            ),
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                          ),
                        ),
                      ],
                    ),
                  ),
                  const SizedBox(width: 8),
                  Flexible(
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Container(
                          width: 7,
                          height: 7,
                          decoration: const BoxDecoration(
                            color: AppColors.error,
                            shape: BoxShape.circle,
                          ),
                        ),
                        const SizedBox(width: 6),
                        Flexible(
                          child: Text.rich(
                            TextSpan(
                              text: isHi ? 'अस्वीकृत: ' : 'Rejected: ',
                              style: SC1Typography.ui(
                                fontSize: 12,
                                fontWeight: FontWeight.w500,
                                color: SC1Colors.textBody,
                              ),
                              children: [
                                TextSpan(
                                  text: formatRupeeIndian(totals.totalRejected),
                                  style: SC1Typography.mono(
                                    fontSize: 12,
                                    fontWeight: FontWeight.w700,
                                    color: SC1Colors.textPrimary,
                                  ),
                                ),
                              ],
                            ),
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                          ),
                        ),
                      ],
                    ),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildBucketColumn({
    required Key key,
    required bool selected,
    required String title,
    required String subtitle,
    required double paidAmount,
    required double pendingAmount,
    required bool isHi,
    required VoidCallback onTap,
  }) {
    final pendingText = isHi
        ? 'भुगतान • ${formatRupeeIndian(pendingAmount)} पेंडिंग'
        : 'Paid • ${formatRupeeIndian(pendingAmount)} pending';

    return Material(
      color: selected ? SC1Colors.warmPaper : Colors.white,
      child: InkWell(
        key: key,
        onTap: onTap,
        child: Container(
          decoration: BoxDecoration(
            border: Border(
              top: BorderSide(
                color: selected ? SC1Colors.graphite : Colors.transparent,
                width: 2.5,
              ),
            ),
          ),
          padding: const EdgeInsets.fromLTRB(14, 12, 12, 14),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                title,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: SC1Typography.ui(
                  fontSize: 13,
                  fontWeight: FontWeight.w700,
                  color: SC1Colors.textPrimary,
                ),
              ),
              const SizedBox(height: 1),
              Text(
                subtitle,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: SC1Typography.ui(
                  fontSize: 11,
                  color: SC1Colors.textMuted,
                ),
              ),
              const SizedBox(height: 8),
              FittedBox(
                fit: BoxFit.scaleDown,
                alignment: Alignment.centerLeft,
                child: Text(
                  formatRupeeIndian(paidAmount),
                  style: SC1Typography.mono(
                    fontSize: 22,
                    fontWeight: FontWeight.w700,
                    color: SC1Colors.textPrimary,
                  ),
                ),
              ),
              const SizedBox(height: 5),
              Row(
                crossAxisAlignment: CrossAxisAlignment.center,
                children: [
                  const Icon(
                    Icons.check_circle_rounded,
                    size: 13,
                    color: SC1Colors.liveGreen,
                  ),
                  const SizedBox(width: 4),
                  Expanded(
                    child: Text(
                      pendingText,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: SC1Typography.ui(
                        fontSize: 11,
                        color: SC1Colors.textMuted,
                      ),
                    ),
                  ),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _buildFilterChips({
    required bool isHi,
    required int allCount,
    required int pendingCount,
    required int approvedCount,
    required int rejectedCount,
  }) {
    final filters = [
      (key: 'ALL', label: '${isHi ? 'सभी' : 'All'} ($allCount)'),
      (
        key: 'PENDING_REVIEW',
        label: '${isHi ? 'पेंडिंग' : 'Pending'} ($pendingCount)',
      ),
      (
        key: 'APPROVED',
        label: '${isHi ? 'मंजूर' : 'Approved'} ($approvedCount)',
      ),
      (
        key: 'REJECTED',
        label: '${isHi ? 'अस्वीकृत' : 'Rejected'} ($rejectedCount)',
      ),
    ];

    return SingleChildScrollView(
      scrollDirection: Axis.horizontal,
      padding: const EdgeInsets.symmetric(horizontal: 16),
      child: Row(
        children: filters.map((f) {
          final isSelected = _selectedStatusFilter == f.key;
          return Padding(
            padding: const EdgeInsets.only(right: 8),
            child: InkWell(
              key: ValueKey('chip_${f.key}'),
              onTap: () => setState(() => _selectedStatusFilter = f.key),
              borderRadius: BorderRadius.circular(20),
              child: Container(
                padding: const EdgeInsets.symmetric(
                  horizontal: 14,
                  vertical: 8,
                ),
                decoration: BoxDecoration(
                  color: isSelected
                      ? SC1Colors.graphite
                      : SC1Colors.cardSurface,
                  borderRadius: BorderRadius.circular(20),
                  border: Border.all(
                    color: isSelected
                        ? SC1Colors.graphite
                        : SC1Colors.warmStoneBorder,
                    width: 1,
                  ),
                ),
                child: Text(
                  f.label,
                  style: SC1Typography.ui(
                    fontSize: 13,
                    fontWeight:
                        isSelected ? FontWeight.w700 : FontWeight.w500,
                    color: isSelected ? Colors.white : SC1Colors.textBody,
                  ),
                ),
              ),
            ),
          );
        }).toList(),
      ),
    );
  }

  Widget _buildExpenseCard(
    BuildContext context,
    Map<String, dynamic> exp,
    bool isHi,
  ) {
    final category = (exp['category'] ?? 'MISCELLANEOUS').toString().toUpperCase();
    final rawStatus = (exp['status'] ?? 'SUBMITTED').toString().toUpperCase();
    final normalizedStatus = _normalizedStatus(exp);
    final isOffline = exp['is_offline'] == true || rawStatus == 'QUEUED_OFFLINE';
    final rejectionReason = exp['rejection_reason'] ?? exp['reviewer_notes'];
    final isRejected = normalizedStatus == 'REJECTED' ||
        rawStatus == 'CORRECTION_REQUESTED';

    final date = _parseRecordDate(exp);
    final formattedDate = DateFormat('dd MMM yyyy • hh:mm a').format(date);

    final amount = _recordAmount(exp);
    final catConfig = _getCategoryConfig(category, exp, isHi);
    final statConfig = _getStatusConfig(normalizedStatus, isHi, isOffline: isOffline);

    final rawTitle = (exp['title'] ?? '').toString();
    final displayTitle = cleanExpenseTitle(rawTitle, catConfig.label);

    return Container(
      decoration: BoxDecoration(
        color: SC1Colors.cardSurface,
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: SC1Colors.cardBorder, width: 1),
        boxShadow: SC1Colors.cardShadow,
      ),
      child: InkWell(
        borderRadius: BorderRadius.circular(14),
        onTap: () => _showExpenseDetailsBottomSheet(
          context,
          exp,
          catConfig,
          statConfig,
        ),
        child: Padding(
          padding: const EdgeInsets.all(14),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              // Top Row: Leading icon tile + Title/Pill/Time + Right Status/Amount
              Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Container(
                    width: 40,
                    height: 40,
                    decoration: BoxDecoration(
                      color: catConfig.bgColor,
                      borderRadius: BorderRadius.circular(10),
                    ),
                    child: Icon(
                      catConfig.icon,
                      color: catConfig.iconColor,
                      size: 20,
                    ),
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          displayTitle,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: SC1Typography.ui(
                            fontSize: 15,
                            fontWeight: FontWeight.w700,
                            color: SC1Colors.textPrimary,
                          ),
                        ),
                        const SizedBox(height: 5),
                        Container(
                          padding: const EdgeInsets.symmetric(
                            horizontal: 8,
                            vertical: 2.5,
                          ),
                          decoration: BoxDecoration(
                            color: SC1Colors.warmStone,
                            borderRadius: BorderRadius.circular(6),
                          ),
                          child: Text(
                            catConfig.label,
                            style: SC1Typography.ui(
                              fontSize: 11,
                              fontWeight: FontWeight.w600,
                              color: SC1Colors.textBody,
                            ),
                          ),
                        ),
                        const SizedBox(height: 5),
                        Text(
                          formattedDate,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: SC1Typography.ui(
                            fontSize: 12,
                            color: SC1Colors.textMuted,
                          ),
                        ),
                      ],
                    ),
                  ),
                  const SizedBox(width: 10),
                  Column(
                    crossAxisAlignment: CrossAxisAlignment.end,
                    children: [
                      _buildStatusBadge(statConfig),
                      const SizedBox(height: 8),
                      Text(
                        formatRupeeIndian(amount),
                        style: SC1Typography.mono(
                          fontSize: 16,
                          fontWeight: FontWeight.w700,
                          color: SC1Colors.textPrimary,
                        ),
                      ),
                    ],
                  ),
                ],
              ),

              // Optional Rejection Block (only when rejected / correction requested)
              if (isRejected &&
                  rejectionReason != null &&
                  rejectionReason.toString().trim().isNotEmpty) ...[
                const SizedBox(height: 12),
                Container(
                  padding: const EdgeInsets.symmetric(
                    horizontal: 12,
                    vertical: 10,
                  ),
                  decoration: BoxDecoration(
                    color: const Color(0xFFFDF2F2),
                    borderRadius: BorderRadius.circular(10),
                    border: Border.all(
                      color: const Color(0xFFF2D0D0),
                      width: 1,
                    ),
                  ),
                  child: Row(
                    crossAxisAlignment: CrossAxisAlignment.center,
                    children: [
                      const Icon(
                        Icons.error_outline_rounded,
                        size: 16,
                        color: AppColors.error,
                      ),
                      const SizedBox(width: 8),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              isHi ? 'अस्वीकृति कारण:' : 'Rejection Reason:',
                              style: SC1Typography.ui(
                                fontSize: 11.5,
                                fontWeight: FontWeight.w700,
                                color: AppColors.error,
                              ),
                            ),
                            Text(
                              rejectionReason.toString().trim(),
                              maxLines: 2,
                              overflow: TextOverflow.ellipsis,
                              style: SC1Typography.ui(
                                fontSize: 12,
                                color: SC1Colors.textBody,
                              ),
                            ),
                          ],
                        ),
                      ),
                      if (exp['is_wallet_entry'] != true) ...[
                        const SizedBox(width: 8),
                        Material(
                          color: SC1Colors.warmStone,
                          borderRadius: BorderRadius.circular(8),
                          child: InkWell(
                            key: ValueKey('btn_resubmit_${exp['id']}'),
                            borderRadius: BorderRadius.circular(8),
                            onTap: () async {
                              await context.push('/expense/create', extra: exp);
                              ref.invalidate(driverExpensesProvider);
                            },
                            child: Container(
                              padding: const EdgeInsets.symmetric(
                                horizontal: 10,
                                vertical: 7,
                              ),
                              decoration: BoxDecoration(
                                borderRadius: BorderRadius.circular(8),
                                border: Border.all(
                                  color: SC1Colors.warmStoneBorder,
                                  width: 1,
                                ),
                              ),
                              child: Row(
                                mainAxisSize: MainAxisSize.min,
                                children: [
                                  const Icon(
                                    Icons.edit_outlined,
                                    size: 13,
                                    color: SC1Colors.textPrimary,
                                  ),
                                  const SizedBox(width: 4),
                                  Text(
                                    isHi ? 'सुधारें और भेजें' : 'Edit & Resubmit',
                                    style: SC1Typography.ui(
                                      fontSize: 11.5,
                                      fontWeight: FontWeight.w600,
                                      color: SC1Colors.textPrimary,
                                    ),
                                  ),
                                ],
                              ),
                            ),
                          ),
                        ),
                      ],
                    ],
                  ),
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }

  Widget _buildStatusBadge(_StatusConfig config) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3.5),
      decoration: BoxDecoration(
        color: config.backgroundColor,
        borderRadius: BorderRadius.circular(12),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(config.icon, size: 12, color: config.textColor),
          const SizedBox(width: 4),
          Text(
            config.label,
            style: SC1Typography.ui(
              color: config.textColor,
              fontWeight: FontWeight.w700,
              fontSize: 11,
            ),
          ),
        ],
      ),
    );
  }

  void _showExpenseDetailsBottomSheet(
    BuildContext context,
    Map<String, dynamic> exp,
    _CategoryConfig catConfig,
    _StatusConfig statConfig,
  ) {
    final receiptUrl = exp['receipt_url'] ?? exp['receipt_reference'];
    final rejectionReason = exp['rejection_reason'] ?? exp['reviewer_notes'];
    final metadata = exp['expense_metadata'] as Map<String, dynamic>?;

    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      backgroundColor: Colors.white,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(20)),
      ),
      builder: (context) {
        return DraggableScrollableSheet(
          initialChildSize: 0.65,
          maxChildSize: 0.92,
          minChildSize: 0.4,
          expand: false,
          builder: (context, scrollController) {
            return SingleChildScrollView(
              controller: scrollController,
              padding: const EdgeInsets.all(20),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Center(
                    child: Container(
                      width: 40,
                      height: 4,
                      margin: const EdgeInsets.only(bottom: 16),
                      decoration: BoxDecoration(
                        color: SC1Colors.warmStoneBorder,
                        borderRadius: BorderRadius.circular(2),
                      ),
                    ),
                  ),
                  Row(
                    mainAxisAlignment: MainAxisAlignment.spaceBetween,
                    children: [
                      Text(
                        'Claim Details',
                        style: SC1Typography.ui(
                          fontSize: 18,
                          fontWeight: FontWeight.w700,
                        ),
                      ),
                      _buildStatusBadge(statConfig),
                    ],
                  ),
                  const SizedBox(height: 16),
                  Container(
                    padding: const EdgeInsets.all(16),
                    decoration: BoxDecoration(
                      color: SC1Colors.warmPaper,
                      borderRadius: BorderRadius.circular(12),
                      border: Border.all(color: SC1Colors.cardBorder),
                    ),
                    child: Column(
                      children: [
                        _buildDetailRow(
                          'Claim ID',
                          (exp['business_id'] ?? '#${exp['id'] ?? 'N/A'}')
                              .toString(),
                          mono: true,
                        ),
                        const Divider(height: 16, color: SC1Colors.divider),
                        _buildDetailRow('Category', catConfig.label),
                        const Divider(height: 16, color: SC1Colors.divider),
                        _buildDetailRow(
                          'Claimed Amount',
                          formatRupeeIndian(_recordAmount(exp)),
                          mono: true,
                        ),
                        if (exp['approved_amount'] != null) ...[
                          const Divider(height: 16, color: SC1Colors.divider),
                          _buildDetailRow(
                            'Approved Amount',
                            formatRupeeIndian(
                              double.tryParse(
                                    exp['approved_amount'].toString(),
                                  ) ??
                                  0,
                            ),
                            isHighlight: true,
                            mono: true,
                          ),
                        ],
                        if (exp['vehicle_plate'] != null) ...[
                          const Divider(height: 16, color: SC1Colors.divider),
                          _buildDetailRow(
                            'Vehicle',
                            formatIndianPlate(exp['vehicle_plate'].toString()),
                            mono: true,
                          ),
                        ],
                      ],
                    ),
                  ),
                  if (metadata != null && metadata.isNotEmpty) ...[
                    const SizedBox(height: 16),
                    Text(
                      'Specific Details',
                      style: SC1Typography.ui(
                        fontWeight: FontWeight.w700,
                        fontSize: 14,
                      ),
                    ),
                    const SizedBox(height: 8),
                    Container(
                      padding: const EdgeInsets.all(14),
                      decoration: BoxDecoration(
                        color: SC1Colors.warmPaper,
                        borderRadius: BorderRadius.circular(12),
                        border: Border.all(color: SC1Colors.cardBorder),
                      ),
                      child: Column(
                        children: metadata.entries.map((entry) {
                          return Padding(
                            padding: const EdgeInsets.symmetric(vertical: 4),
                            child: _buildDetailRow(
                              entry.key.replaceAll('_', ' ').toUpperCase(),
                              entry.value.toString(),
                            ),
                          );
                        }).toList(),
                      ),
                    ),
                  ],
                  if (rejectionReason != null &&
                      rejectionReason.toString().isNotEmpty) ...[
                    const SizedBox(height: 16),
                    Container(
                      width: double.infinity,
                      padding: const EdgeInsets.all(12),
                      decoration: BoxDecoration(
                        color: const Color(0xFFFDF2F2),
                        borderRadius: BorderRadius.circular(10),
                        border: Border.all(color: const Color(0xFFF2D0D0)),
                      ),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            'Rejection Reason:',
                            style: SC1Typography.ui(
                              fontWeight: FontWeight.w700,
                              color: AppColors.error,
                              fontSize: 13,
                            ),
                          ),
                          const SizedBox(height: 4),
                          Text(
                            rejectionReason.toString(),
                            style: SC1Typography.ui(
                              fontSize: 13,
                              color: SC1Colors.textBody,
                            ),
                          ),
                        ],
                      ),
                    ),
                  ],
                  if (receiptUrl != null &&
                      receiptUrl.toString().isNotEmpty) ...[
                    const SizedBox(height: 16),
                    Text(
                      'Receipt',
                      style: SC1Typography.ui(
                        fontWeight: FontWeight.w700,
                        fontSize: 14,
                      ),
                    ),
                    const SizedBox(height: 8),
                    ClipRRect(
                      borderRadius: BorderRadius.circular(12),
                      child: ImagePreview(source: receiptUrl.toString()),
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

  Widget _buildDetailRow(
    String label,
    String value, {
    bool isHighlight = false,
    bool mono = false,
  }) {
    return Row(
      mainAxisAlignment: MainAxisAlignment.spaceBetween,
      children: [
        Text(
          label,
          style: SC1Typography.ui(color: SC1Colors.textMuted, fontSize: 13),
        ),
        const SizedBox(width: 12),
        Flexible(
          child: Text(
            value,
            textAlign: TextAlign.right,
            style: mono
                ? SC1Typography.mono(
                    fontWeight: FontWeight.w700,
                    color: isHighlight
                        ? AppColors.success
                        : SC1Colors.textPrimary,
                    fontSize: 13,
                  )
                : SC1Typography.ui(
                    fontWeight: FontWeight.w600,
                    color: isHighlight
                        ? AppColors.success
                        : SC1Colors.textPrimary,
                    fontSize: 13,
                  ),
          ),
        ),
      ],
    );
  }

  _CategoryConfig _getCategoryConfig(
    String cat,
    Map<String, dynamic> record,
    bool isHi,
  ) {
    final text = '${record['title'] ?? ''} $cat'.toLowerCase();

    if (cat == 'FUEL' || text.contains('diesel') || text.contains('fuel')) {
      return _CategoryConfig(
        isHi ? 'डीजल' : 'Diesel',
        Icons.local_gas_station_rounded,
        const Color(0xFFD9A11B),
        const Color(0xFFFDF3DC),
      );
    }
    if (cat == 'SALARY' || text.contains('salary')) {
      return _CategoryConfig(
        isHi ? 'सैलरी' : 'Salary',
        Icons.account_balance_wallet_outlined,
        SC1Colors.liveGreen,
        const Color(0xFFE8F3EC),
      );
    }
    if (cat == 'FOOD' ||
        cat == 'FOOD_ALLOWANCE' ||
        cat == 'ALLOWANCE' ||
        cat == 'DRIVER_ALLOWANCE' ||
        cat == 'ADVANCE' ||
        text.contains('bhatta') ||
        text.contains('allowance')) {
      return _CategoryConfig(
        isHi ? 'भत्ता' : 'Bhatta',
        Icons.account_balance_wallet_outlined,
        SC1Colors.liveGreen,
        const Color(0xFFE8F3EC),
      );
    }
    if (text.contains('clean') || text.contains('wash')) {
      return _CategoryConfig(
        isHi ? 'सफाई' : 'Cleaning',
        Icons.local_car_wash_outlined,
        SC1Colors.textBody,
        SC1Colors.divider,
      );
    }
    if (cat == 'TOLL' || text.contains('toll')) {
      return _CategoryConfig(
        isHi ? 'टोल' : 'Toll',
        Icons.receipt_long_outlined,
        SC1Colors.textBody,
        SC1Colors.divider,
      );
    }
    if (cat == 'MAINTENANCE' ||
        cat == 'REPAIR' ||
        text.contains('repair') ||
        text.contains('maint') ||
        text.contains('tyre')) {
      return _CategoryConfig(
        isHi ? 'रिपेयर' : 'Maintenance',
        Icons.build_outlined,
        SC1Colors.textBody,
        SC1Colors.divider,
      );
    }
    return _CategoryConfig(
      isHi ? 'खर्चा' : 'Expense',
      Icons.receipt_long_outlined,
      SC1Colors.textBody,
      SC1Colors.divider,
    );
  }

  _StatusConfig _getStatusConfig(
    String normalizedStatus,
    bool isHi, {
    bool isOffline = false,
  }) {
    if (isOffline) {
      return _StatusConfig(
        isHi ? 'पेंडिंग' : 'Pending',
        Icons.schedule_rounded,
        AppColors.warning,
        AppColors.warningBg,
      );
    }
    switch (normalizedStatus) {
      case 'APPROVED':
        return _StatusConfig(
          isHi ? 'मंजूर' : 'Approved',
          Icons.check_circle_rounded,
          AppColors.success,
          AppColors.successBg,
        );
      case 'REJECTED':
        return _StatusConfig(
          isHi ? 'अस्वीकृत' : 'Rejected',
          Icons.cancel_rounded,
          AppColors.error,
          AppColors.errorBg,
        );
      default:
        return _StatusConfig(
          isHi ? 'पेंडिंग' : 'Pending',
          Icons.schedule_rounded,
          AppColors.warning,
          AppColors.warningBg,
        );
    }
  }
}

class _BucketTotals {
  const _BucketTotals({
    required this.driverPaid,
    required this.driverPending,
    required this.vehiclePaid,
    required this.vehiclePending,
    required this.totalPending,
    required this.totalRejected,
  });

  final double driverPaid;
  final double driverPending;
  final double vehiclePaid;
  final double vehiclePending;
  final double totalPending;
  final double totalRejected;
}

class _CategoryConfig {
  const _CategoryConfig(
    this.label,
    this.icon,
    this.iconColor,
    this.bgColor,
  );

  final String label;
  final IconData icon;
  final Color iconColor;
  final Color bgColor;
}

class _StatusConfig {
  const _StatusConfig(
    this.label,
    this.icon,
    this.textColor,
    this.backgroundColor,
  );

  final String label;
  final IconData icon;
  final Color textColor;
  final Color backgroundColor;
}
