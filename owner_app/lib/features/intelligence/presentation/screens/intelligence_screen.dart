import 'dart:math' as math;
import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:intl/intl.dart';
import 'package:url_launcher/url_launcher.dart';
import '../../../../core/config/app_config.dart';
import '../../../../core/theme/app_colors.dart';
import '../../../../core/widgets/empty_state_widget.dart';
import '../../../../core/widgets/error_state_widget.dart';
import '../../../../core/widgets/vahan_components.dart';
import '../../../fleet/presentation/providers/fleet_provider.dart';
import '../../data/analytics_repository.dart';

class IntelligenceScreen extends ConsumerStatefulWidget {
  const IntelligenceScreen({super.key});

  @override
  ConsumerState<IntelligenceScreen> createState() => _IntelligenceScreenState();
}

class _IntelligenceScreenState extends ConsumerState<IntelligenceScreen>
    with SingleTickerProviderStateMixin {
  late TabController _tabController;
  String _period = '30d';
  int? _vehicleId;
  int? _driverId;
  bool _comparePrev = true;
  bool _loading = true;
  String? _error;

  Map<String, dynamic>? _overview;
  Map<String, dynamic>? _financial;
  Map<String, dynamic>? _drivers;
  Map<String, dynamic>? _fuel;
  Map<String, dynamic>? _routes;
  Map<String, dynamic>? _compliance;
  List<Map<String, dynamic>> _templates = [];

  @override
  void initState() {
    super.initState();
    _tabController = TabController(length: 5, vsync: this);
    _loadAll();
  }

  @override
  void dispose() {
    _tabController.dispose();
    super.dispose();
  }

  Future<void> _loadAll() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    final repo = ref.read(analyticsRepositoryProvider);
    try {
      final results = await Future.wait([
        repo.getOverview(
            period: _period, vehicleId: _vehicleId, driverId: _driverId),
        repo
            .getFinancial(
                period: _period, vehicleId: _vehicleId, driverId: _driverId)
            .catchError((_) => <String, dynamic>{}),
        repo
            .getDriverPerformance(period: _period, driverId: _driverId)
            .catchError((_) => <String, dynamic>{}),
        repo
            .getFuelAnalytics(period: _period, vehicleId: _vehicleId)
            .catchError((_) => <String, dynamic>{}),
        repo
            .getRouteAnalytics(period: _period)
            .catchError((_) => <String, dynamic>{}),
        repo.getComplianceAnalytics().catchError((_) => <String, dynamic>{}),
        repo.getReportTemplates().catchError((_) => <Map<String, dynamic>>[]),
      ]);
      if (!mounted) return;
      setState(() {
        _overview = results[0] as Map<String, dynamic>;
        _financial = results[1] as Map<String, dynamic>;
        _drivers = results[2] as Map<String, dynamic>;
        _fuel = results[3] as Map<String, dynamic>;
        _routes = results[4] as Map<String, dynamic>;
        _compliance = results[5] as Map<String, dynamic>;
        _templates = results[6] as List<Map<String, dynamic>>;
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

  String _formatKpiValue(Map<String, dynamic> kpi) {
    final val = kpi['value'];
    if (val == null) return 'Unavailable';
    final numVal = val is num ? val : num.tryParse(val.toString()) ?? 0;
    final fmt = (kpi['format'] ?? '').toString();
    final unit = (kpi['unit'] ?? '').toString();
    if (fmt == 'currency' || unit == 'INR') {
      return '₹${NumberFormat('#,##0.##').format(numVal)}';
    }
    if (fmt == 'percent' || unit == '%') {
      return '${numVal.toStringAsFixed(1)}%';
    }
    if (fmt == 'integer') {
      return NumberFormat('#,##0').format(numVal);
    }
    if (unit.isNotEmpty) {
      return '${numVal.toStringAsFixed(2)} $unit';
    }
    return numVal.toString();
  }

  Future<void> _exportInstantReport(String templateCode, String format) async {
    final uri = Uri.parse(
      '${AppConfig.normalizedApiBaseUrl}/api/v1/analytics/export?template_code=$templateCode&period=$_period&format=$format',
    );
    if (await canLaunchUrl(uri)) {
      await launchUrl(uri, mode: LaunchMode.externalApplication);
    } else if (mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Could not open export download URL.')),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    final vehicles = ref.watch(vehiclesProvider).valueOrNull ?? const [];
    final drivers = ref.watch(driversProvider).valueOrNull ?? const [];

    return Scaffold(
      appBar: AppBar(
        title: const Text('Fleet Intelligence'),
        actions: [
          IconButton(
            icon: const Icon(Icons.smart_toy_outlined),
            tooltip: 'Open AI Copilot',
            onPressed: () => context.push('/copilot'),
          ),
          IconButton(
            icon: const Icon(Icons.refresh_rounded),
            onPressed: _loadAll,
          ),
        ],
        bottom: TabBar(
          controller: _tabController,
          isScrollable: true,
          tabs: const [
            Tab(text: 'Overview'),
            Tab(text: 'Financials'),
            Tab(text: 'Fuel & GPS'),
            Tab(text: 'Drivers'),
            Tab(text: 'Routes & Reports'),
          ],
        ),
      ),
      body: Column(
        children: [
          // Filter Header Bar
          Container(
            padding: const EdgeInsets.fromLTRB(12, 8, 12, 8),
            decoration: BoxDecoration(
              color: Theme.of(context).cardColor,
              border: Border(
                bottom: BorderSide(color: Colors.grey.withValues(alpha: 0.16)),
              ),
            ),
            child: Column(
              children: [
                SingleChildScrollView(
                  scrollDirection: Axis.horizontal,
                  child: Row(
                    children: [
                      for (final p in const {
                        '7d': '7D',
                        '30d': '30D',
                        '90d': '90D',
                        'mtd': 'MTD',
                        'ytd': 'YTD',
                        'all': 'All Time',
                      }.entries)
                        Padding(
                          padding: const EdgeInsets.only(right: 6),
                          child: ChoiceChip(
                            label: Text(p.value,
                                style: const TextStyle(fontSize: 12)),
                            selected: _period == p.key,
                            onSelected: (_) {
                              setState(() => _period = p.key);
                              _loadAll();
                            },
                          ),
                        ),
                      FilterChip(
                        label: const Text('Compare Prev',
                            style: TextStyle(fontSize: 12)),
                        selected: _comparePrev,
                        onSelected: (v) => setState(() => _comparePrev = v),
                      ),
                    ],
                  ),
                ),
                const SizedBox(height: 6),
                Row(
                  children: [
                    Expanded(
                      child: DropdownButtonFormField<int?>(
                        initialValue: _vehicleId,
                        isDense: true,
                        decoration: const InputDecoration(
                          labelText: 'Vehicle',
                          contentPadding:
                              EdgeInsets.symmetric(horizontal: 10, vertical: 8),
                        ),
                        items: [
                          const DropdownMenuItem<int?>(
                              value: null, child: Text('All Vehicles')),
                          ...vehicles.map((v) => DropdownMenuItem<int?>(
                              value: v.id, child: Text(v.licensePlate))),
                        ],
                        onChanged: (v) {
                          setState(() => _vehicleId = v);
                          _loadAll();
                        },
                      ),
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      child: DropdownButtonFormField<int?>(
                        initialValue: _driverId,
                        isDense: true,
                        decoration: const InputDecoration(
                          labelText: 'Driver',
                          contentPadding:
                              EdgeInsets.symmetric(horizontal: 10, vertical: 8),
                        ),
                        items: [
                          const DropdownMenuItem<int?>(
                              value: null, child: Text('All Drivers')),
                          ...drivers.map((d) => DropdownMenuItem<int?>(
                              value: d.id, child: Text(d.name))),
                        ],
                        onChanged: (v) {
                          setState(() => _driverId = v);
                          _loadAll();
                        },
                      ),
                    ),
                  ],
                ),
              ],
            ),
          ),
          Expanded(
            child: _loading
                ? const Center(child: CircularProgressIndicator())
                : _error != null
                    ? ErrorStateWidget(message: _error!, onRetry: _loadAll)
                    : TabBarView(
                        controller: _tabController,
                        children: [
                          _buildOverviewTab(),
                          _buildFinancialTab(),
                          _buildFuelGpsTab(),
                          _buildDriversTab(),
                          _buildRoutesReportsTab(),
                        ],
                      ),
          ),
        ],
      ),
    );
  }

  Widget _buildOverviewTab() {
    final kpis = (_overview?['kpis'] is List
            ? (_overview!['kpis'] as List).whereType<Map>()
            : const <Map>[])
        .map((e) => Map<String, dynamic>.from(e))
        .toList();
    final trends = (_overview?['trends'] is List
            ? (_overview!['trends'] as List).whereType<Map>()
            : const <Map>[])
        .map((e) => Map<String, dynamic>.from(e))
        .toList();
    final comp = _compliance?['summary'] is Map
        ? Map<String, dynamic>.from(_compliance!['summary'] as Map)
        : (_overview?['compliance_summary'] is Map
            ? Map<String, dynamic>.from(_overview!['compliance_summary'] as Map)
            : <String, dynamic>{});

    return RefreshIndicator(
      onRefresh: _loadAll,
      child: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          if (trends.isNotEmpty) ...[
            VahanCard(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Text(
                    'Revenue vs Expenditure Trend',
                    style: TextStyle(fontWeight: FontWeight.w700, fontSize: 15),
                  ),
                  const SizedBox(height: 12),
                  SizedBox(
                    height: 190,
                    child: _buildRevenueExpenseChart(trends),
                  ),
                  const SizedBox(height: 8),
                  const Row(
                    mainAxisAlignment: MainAxisAlignment.center,
                    children: [
                      _ChartLegend(color: AppColors.primary, label: 'Revenue'),
                      SizedBox(width: 16),
                      _ChartLegend(
                          color: AppColors.statusAmber, label: 'Expenditure'),
                    ],
                  ),
                ],
              ),
            ),
            const SizedBox(height: 16),
          ],
          if (comp.isNotEmpty) ...[
            VahanCard(
              padding: const EdgeInsets.all(14),
              onTap: () => context.push('/documents'),
              child: Row(
                children: [
                  const Icon(Icons.verified_user_rounded,
                      color: AppColors.primary),
                  const SizedBox(width: 12),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        const Text('Document & Compliance Pulse',
                            style: TextStyle(fontWeight: FontWeight.w700)),
                        const SizedBox(height: 2),
                        Text(
                          'Valid: ${comp['valid_documents'] ?? 0} • Expiring 30d: ${comp['expiring_in_30_days'] ?? 0} • Expired: ${comp['expired_documents'] ?? 0}',
                          style:
                              const TextStyle(fontSize: 12, color: Colors.grey),
                        ),
                      ],
                    ),
                  ),
                  const Icon(Icons.chevron_right_rounded),
                ],
              ),
            ),
            const SizedBox(height: 16),
          ],
          GridView.builder(
            shrinkWrap: true,
            physics: const NeverScrollableScrollPhysics(),
            gridDelegate: const SliverGridDelegateWithFixedCrossAxisCount(
              crossAxisCount: 2,
              crossAxisSpacing: 10,
              mainAxisSpacing: 10,
              childAspectRatio: 1.38,
            ),
            itemCount: kpis.length,
            itemBuilder: (ctx, idx) {
              final k = kpis[idx];
              final delta = k['delta_pct'];
              final trend = (k['trend'] ?? '').toString();
              final unavailable = k['value'] == null;
              final formula = (k['formula'] ?? '').toString();
              return VahanCard(
                padding: const EdgeInsets.all(12),
                onTap: () {
                  if (formula.isNotEmpty) {
                    ScaffoldMessenger.of(context).showSnackBar(
                      SnackBar(
                          content: Text(
                              '${k['label']}: $formula${k['unavailable_reason'] != null && unavailable ? ' (${k['unavailable_reason']})' : ''}')),
                    );
                  }
                },
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                  children: [
                    Row(
                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                      children: [
                        Expanded(
                          child: Text(
                            (k['label'] ?? k['code'] ?? 'KPI').toString(),
                            maxLines: 2,
                            overflow: TextOverflow.ellipsis,
                            style: const TextStyle(
                                fontSize: 12, fontWeight: FontWeight.w600),
                          ),
                        ),
                        if (_comparePrev && delta != null)
                          Text(
                            '${trend == 'DOWN' ? '▼' : '▲'} ${delta.toString()}%',
                            style: TextStyle(
                              fontSize: 11,
                              fontWeight: FontWeight.w700,
                              color: trend == 'DOWN'
                                  ? AppColors.statusRed
                                  : AppColors.statusGreen,
                            ),
                          ),
                      ],
                    ),
                    Text(
                      _formatKpiValue(k),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: TextStyle(
                        fontSize: unavailable ? 14 : 18,
                        fontWeight: FontWeight.w800,
                        color: unavailable ? Colors.grey : null,
                      ),
                    ),
                  ],
                ),
              );
            },
          ),
        ],
      ),
    );
  }

  Widget _buildRevenueExpenseChart(List<Map<String, dynamic>> trends) {
    final slice = trends.length > 6 ? trends.sublist(trends.length - 6) : trends;
    double maxY = 10;
    for (final t in slice) {
      maxY = math.max(
          maxY,
          math.max(
              ((t['revenue'] ?? 0) as num).toDouble(),
              ((t['expenditure'] ?? 0) as num).toDouble()));
    }

    return BarChart(
      BarChartData(
        maxY: maxY * 1.18,
        gridData: const FlGridData(show: true, drawVerticalLine: false),
        borderData: FlBorderData(show: false),
        titlesData: FlTitlesData(
          rightTitles:
              const AxisTitles(sideTitles: SideTitles(showTitles: false)),
          topTitles:
              const AxisTitles(sideTitles: SideTitles(showTitles: false)),
          leftTitles: AxisTitles(
            sideTitles: SideTitles(
              showTitles: true,
              reservedSize: 42,
              getTitlesWidget: (v, _) => Text(
                NumberFormat.compact().format(v),
                style: const TextStyle(fontSize: 10, color: Colors.grey),
              ),
            ),
          ),
          bottomTitles: AxisTitles(
            sideTitles: SideTitles(
              showTitles: true,
              getTitlesWidget: (v, _) {
                final idx = v.toInt();
                if (idx < 0 || idx >= slice.length) return const SizedBox();
                return Padding(
                  padding: const EdgeInsets.only(top: 6),
                  child: Text(
                    (slice[idx]['period'] ?? '').toString(),
                    style: const TextStyle(fontSize: 10, color: Colors.grey),
                  ),
                );
              },
            ),
          ),
        ),
        barGroups: [
          for (int i = 0; i < slice.length; i++)
            BarChartGroupData(
              x: i,
              barRods: [
                BarChartRodData(
                  toY: ((slice[i]['revenue'] ?? 0) as num).toDouble(),
                  color: AppColors.primary,
                  width: 10,
                  borderRadius: BorderRadius.circular(3),
                ),
                BarChartRodData(
                  toY: ((slice[i]['expenditure'] ?? 0) as num).toDouble(),
                  color: AppColors.statusAmber,
                  width: 10,
                  borderRadius: BorderRadius.circular(3),
                ),
              ],
            ),
        ],
      ),
    );
  }

  Widget _buildFinancialTab() {
    final fin = _financial ?? {};
    final prof = fin['profitability'] is Map
        ? Map<String, dynamic>.from(fin['profitability'] as Map)
        : fin;
    final vehiclePnl = prof['vehicle_pnl'] is List
        ? (prof['vehicle_pnl'] as List).whereType<Map>().toList()
        : (fin['vehicle_pnl'] is List
            ? (fin['vehicle_pnl'] as List).whereType<Map>().toList()
            : const <Map>[]);
    final expCat = fin['expense_analytics'] is Map &&
            (fin['expense_analytics'] as Map)['by_category'] is List
        ? ((fin['expense_analytics'] as Map)['by_category'] as List)
            .whereType<Map>()
            .toList()
        : const <Map>[];

    if (fin.isEmpty) {
      return const EmptyStateWidget(
        icon: Icons.account_balance_wallet_outlined,
        title: 'Financial Analytics Restricted or Empty',
        message: 'Check payments/expenses permissions or date range.',
      );
    }

    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        if (expCat.isNotEmpty) ...[
          const Text('Expense Breakdown by Category',
              style: TextStyle(fontWeight: FontWeight.bold, fontSize: 15)),
          const SizedBox(height: 8),
          ...expCat.map((c) => Padding(
                padding: const EdgeInsets.only(bottom: 8),
                child: VahanCard(
                  padding: const EdgeInsets.all(12),
                  child: Row(
                    mainAxisAlignment: MainAxisAlignment.spaceBetween,
                    children: [
                      Text((c['category'] ?? 'OTHER').toString(),
                          style: const TextStyle(fontWeight: FontWeight.w600)),
                      Text(
                        '₹${NumberFormat('#,##0').format((c['total'] ?? c['amount'] ?? 0) as num)}',
                        style: const TextStyle(fontWeight: FontWeight.bold),
                      ),
                    ],
                  ),
                ),
              )),
          const SizedBox(height: 16),
        ],
        const Text('Vehicle Profitability',
            style: TextStyle(fontWeight: FontWeight.bold, fontSize: 15)),
        const SizedBox(height: 8),
        if (vehiclePnl.isEmpty)
          const EmptyStateWidget(
            icon: Icons.bar_chart_rounded,
            title: 'No Vehicle P&L Records',
            message: 'Complete trips or log expenses to view profitability.',
          )
        else
          ...vehiclePnl.map((v) {
            final profit = ((v['profit'] ?? 0) as num).toDouble();
            return Padding(
              padding: const EdgeInsets.only(bottom: 10),
              child: VahanCard(
                padding: const EdgeInsets.all(14),
                child: Row(
                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                  children: [
                    Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text((v['registration_number'] ?? 'Vehicle').toString(),
                            style:
                                const TextStyle(fontWeight: FontWeight.bold)),
                        Text(
                          'Rev ₹${NumberFormat('#,##0').format((v['revenue'] ?? 0) as num)} • Exp ₹${NumberFormat('#,##0').format((v['expense'] ?? 0) as num)}',
                          style:
                              const TextStyle(fontSize: 12, color: Colors.grey),
                        ),
                      ],
                    ),
                    Text(
                      '${profit >= 0 ? '+' : ''}₹${NumberFormat('#,##0').format(profit)}',
                      style: TextStyle(
                        fontWeight: FontWeight.w800,
                        color: profit >= 0
                            ? AppColors.statusGreen
                            : AppColors.statusRed,
                      ),
                    ),
                  ],
                ),
              ),
            );
          }),
      ],
    );
  }

  Widget _buildFuelGpsTab() {
    final summary = _fuel?['summary'] is Map
        ? Map<String, dynamic>.from(_fuel!['summary'] as Map)
        : <String, dynamic>{};
    if (summary.isEmpty) {
      return const EmptyStateWidget(
        icon: Icons.local_gas_station_outlined,
        title: 'No Fuel or Telematics Summary',
        message: 'Record fuel fills or activate GPS feeds to analyze mileage.',
      );
    }

    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        VahanCard(
          padding: const EdgeInsets.all(16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  const Text('Fuel & GPS Telemetry Integrity',
                      style:
                          TextStyle(fontWeight: FontWeight.bold, fontSize: 15)),
                  VahanStatusBadge(
                    label: summary['gps_available'] == true
                        ? 'GPS CONNECTED'
                        : 'NO GPS DATA',
                    color: summary['gps_available'] == true
                        ? AppColors.statusGreen
                        : AppColors.statusAmber,
                  ),
                ],
              ),
              const Divider(height: 20),
              _metricRow(
                  'GPS Distance Recorded',
                  summary['gps_distance_km'] != null
                      ? '${summary['gps_distance_km']} km'
                      : 'Unavailable'),
              _metricRow('Completed Trip Distance',
                  '${summary['trip_distance_km'] ?? 0} km'),
              _metricRow('Fuel Discrepancies Flagged',
                  '${summary['fuel_discrepancy_count'] ?? 0}'),
              _metricRow('Total Variance Litres',
                  '${summary['total_variance_liters'] ?? 0} L'),
              _metricRow('Estimated Theft Exposure',
                  '₹${NumberFormat('#,##0').format((summary['estimated_financial_exposure'] ?? 0) as num)}'),
            ],
          ),
        ),
        const SizedBox(height: 12),
        ElevatedButton.icon(
          onPressed: () => context.push('/fuel'),
          icon: const Icon(Icons.local_gas_station),
          label: const Text('Open Fuel & Theft Alerts'),
        ),
      ],
    );
  }

  Widget _buildDriversTab() {
    final list = _drivers?['drivers'] is List
        ? (_drivers!['drivers'] as List).whereType<Map>().toList()
        : const <Map>[];
    if (list.isEmpty) {
      return const EmptyStateWidget(
        icon: Icons.leaderboard_outlined,
        title: 'No Driver Performance Data',
        message: 'Assign trips to drivers to generate performance rankings.',
      );
    }

    return ListView.builder(
      padding: const EdgeInsets.all(16),
      itemCount: list.length,
      itemBuilder: (ctx, idx) {
        final d = list[idx];
        final scoreAvail = d['score_available'] == true;
        return Padding(
          padding: const EdgeInsets.only(bottom: 10),
          child: VahanCard(
            padding: const EdgeInsets.all(14),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    CircleAvatar(
                      radius: 16,
                      backgroundColor: AppColors.primary.withValues(alpha: 0.14),
                      child: Text(
                        '#${idx + 1}',
                        style: const TextStyle(
                            fontSize: 12,
                            fontWeight: FontWeight.bold,
                            color: AppColors.primary),
                      ),
                    ),
                    const SizedBox(width: 10),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text((d['name'] ?? 'Driver').toString(),
                              style:
                                  const TextStyle(fontWeight: FontWeight.bold)),
                          Text(
                            '${d['completed_trips'] ?? 0}/${d['total_trips'] ?? 0} trips • ${d['distance_km'] ?? 0} km',
                            style: const TextStyle(
                                fontSize: 12, color: Colors.grey),
                          ),
                        ],
                      ),
                    ),
                    VahanStatusBadge(
                      label: scoreAvail
                          ? 'Score ${d['performance_score']}'
                          : 'Score N/A',
                      color: scoreAvail
                          ? AppColors.statusGreen
                          : AppColors.coolGray,
                    ),
                  ],
                ),
                const SizedBox(height: 8),
                Wrap(
                  spacing: 12,
                  runSpacing: 4,
                  children: [
                    Text(
                      'OTD: ${d['on_time_delivery_pct'] != null ? '${d['on_time_delivery_pct']}%' : 'N/A'}',
                      style: const TextStyle(fontSize: 12),
                    ),
                    Text(
                      'Mileage: ${d['fuel_efficiency_kmpl'] != null ? '${d['fuel_efficiency_kmpl']} km/L' : 'N/A'}',
                      style: const TextStyle(fontSize: 12),
                    ),
                    Text(
                      'Telemetry: ${d['telemetry_available'] == true ? 'Active' : 'Unavailable'}',
                      style: const TextStyle(fontSize: 12, color: Colors.grey),
                    ),
                  ],
                ),
              ],
            ),
          ),
        );
      },
    );
  }

  Widget _buildRoutesReportsTab() {
    final topRoutes = _routes?['most_profitable_routes'] is List
        ? (_routes!['most_profitable_routes'] as List).whereType<Map>().toList()
        : const <Map>[];
    final routeSummary = _routes?['summary'] is Map
        ? Map<String, dynamic>.from(_routes!['summary'] as Map)
        : <String, dynamic>{};

    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        if (routeSummary.isNotEmpty) ...[
          VahanCard(
            padding: const EdgeInsets.all(14),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text('Route Operations Summary',
                    style: TextStyle(fontWeight: FontWeight.bold)),
                const SizedBox(height: 8),
                _metricRow(
                    'Total Routes', '${routeSummary['total_routes'] ?? 0}'),
                _metricRow('Completion Rate',
                    '${routeSummary['completion_rate_pct'] ?? '-'}%'),
                _metricRow('Route Deviations',
                    '${routeSummary['route_deviations'] ?? 0}'),
                _metricRow('Delayed Deliveries',
                    '${routeSummary['delayed_deliveries'] ?? 0}'),
              ],
            ),
          ),
          const SizedBox(height: 16),
        ],
        const Text('Top Profitable Routes',
            style: TextStyle(fontWeight: FontWeight.bold, fontSize: 15)),
        const SizedBox(height: 8),
        if (topRoutes.isEmpty)
          const Text('No completed route profitability rows for this period.',
              style: TextStyle(color: Colors.grey))
        else
          ...topRoutes.take(5).map((r) => Padding(
                padding: const EdgeInsets.only(bottom: 8),
                child: VahanCard(
                  padding: const EdgeInsets.all(12),
                  child: Row(
                    mainAxisAlignment: MainAxisAlignment.spaceBetween,
                    children: [
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text((r['route'] ?? 'Route').toString(),
                                style: const TextStyle(
                                    fontWeight: FontWeight.w600)),
                            Text('${r['trips'] ?? 0} trips',
                                style: const TextStyle(
                                    fontSize: 12, color: Colors.grey)),
                          ],
                        ),
                      ),
                      Text(
                        '₹${NumberFormat('#,##0').format((r['profit'] ?? 0) as num)}',
                        style: const TextStyle(
                            fontWeight: FontWeight.bold,
                            color: AppColors.primary),
                      ),
                    ],
                  ),
                ),
              )),
        const SizedBox(height: 16),
        const Text('Export Enterprise Reports',
            style: TextStyle(fontWeight: FontWeight.bold, fontSize: 15)),
        const SizedBox(height: 8),
        if (_templates.isEmpty)
          OutlinedButton.icon(
            onPressed: () =>
                _exportInstantReport('EXECUTIVE_BUSINESS', 'csv'),
            icon: const Icon(Icons.download_rounded),
            label: const Text('Export Executive Report (CSV)'),
          )
        else
          ..._templates.take(6).map((tpl) {
            final code = (tpl['code'] ?? 'EXECUTIVE_BUSINESS').toString();
            final name = (tpl['name'] ?? code).toString();
            return Padding(
              padding: const EdgeInsets.only(bottom: 8),
              child: VahanCard(
                padding:
                    const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                child: Row(
                  children: [
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(name,
                              style:
                                  const TextStyle(fontWeight: FontWeight.w600)),
                          if (tpl['category'] != null)
                            Text(tpl['category'].toString(),
                                style: const TextStyle(
                                    fontSize: 11, color: Colors.grey)),
                        ],
                      ),
                    ),
                    IconButton(
                      icon: const Icon(Icons.table_chart_outlined),
                      tooltip: 'Export CSV',
                      onPressed: () => _exportInstantReport(code, 'csv'),
                    ),
                    IconButton(
                      icon: const Icon(Icons.picture_as_pdf_outlined),
                      tooltip: 'Export PDF',
                      onPressed: () => _exportInstantReport(code, 'pdf'),
                    ),
                  ],
                ),
              ),
            );
          }),
      ],
    );
  }

  Widget _metricRow(String label, String value) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 4),
      child: Row(
        mainAxisAlignment: MainAxisAlignment.spaceBetween,
        children: [
          Text(label, style: const TextStyle(color: Colors.grey, fontSize: 13)),
          Text(value,
              style:
                  const TextStyle(fontWeight: FontWeight.w700, fontSize: 13)),
        ],
      ),
    );
  }
}

class _ChartLegend extends StatelessWidget {
  final Color color;
  final String label;

  const _ChartLegend({required this.color, required this.label});

  @override
  Widget build(BuildContext context) {
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        Container(
          width: 10,
          height: 10,
          decoration: BoxDecoration(color: color, shape: BoxShape.circle),
        ),
        const SizedBox(width: 6),
        Text(label, style: const TextStyle(fontSize: 12)),
      ],
    );
  }
}
