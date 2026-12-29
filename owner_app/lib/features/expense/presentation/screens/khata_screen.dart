import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:intl/intl.dart';
import '../../../../core/theme/app_colors.dart';
import '../../../../core/widgets/empty_state_widget.dart';
import '../../../../core/widgets/error_state_widget.dart';
import '../../../../core/widgets/skeleton_loader.dart';
import '../../../../core/widgets/vahan_components.dart';
import '../../../trip/presentation/providers/trip_provider.dart';
import '../../../trip/presentation/screens/trip_detail_screen.dart';
import '../providers/expense_provider.dart';
import 'finance_screen.dart';

class KhataScreen extends ConsumerStatefulWidget {
  const KhataScreen({super.key});

  @override
  ConsumerState<KhataScreen> createState() => _KhataScreenState();
}

class _KhataScreenState extends ConsumerState<KhataScreen>
    with SingleTickerProviderStateMixin {
  late TabController _tabController;

  @override
  void initState() {
    super.initState();
    _tabController = TabController(length: 2, vsync: this);
  }

  @override
  void dispose() {
    _tabController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: const Text('Khata & P&L'),
        actions: [
          TextButton.icon(
            onPressed: () => context.push('/finance/add-expense'),
            icon: const Icon(Icons.add_rounded, size: 18),
            label: const Text('Add Bill'),
          ),
          IconButton(
            icon: const Icon(Icons.payments_outlined),
            tooltip: 'Driver Payments & Advances',
            onPressed: () => context.push('/payments'),
          ),
          IconButton(
            icon: const Icon(Icons.refresh_rounded),
            onPressed: () {
              ref.invalidate(fleetExpensesProvider);
              ref.invalidate(fleetExpenseAnalyticsProvider);
              ref.invalidate(fleetWalletTransactionsProvider);
              ref.invalidate(fleetTripsProvider);
            },
          ),
        ],
        bottom: TabBar(
          controller: _tabController,
          labelColor: AppColors.primary,
          unselectedLabelColor: AppColors.coolGray,
          indicatorColor: AppColors.primary,
          tabs: const [
            Tab(text: 'Driver Khata'),
            Tab(text: 'Trip P&L'),
          ],
        ),
      ),
      body: TabBarView(
        controller: _tabController,
        children: [
          const FinanceScreen(embedded: true),
          _TripPnlTab(),
        ],
      ),
    );
  }
}

class _TripPnlTab extends ConsumerWidget {
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final tripsAsync = ref.watch(fleetTripsProvider);
    final fmt = NumberFormat.currency(
      locale: 'en_IN',
      symbol: '₹',
      decimalDigits: 0,
    );

    return tripsAsync.when(
      loading: () => const Padding(
        padding: EdgeInsets.all(16),
        child: SkeletonLoader(height: 240),
      ),
      error: (err, _) => ErrorStateWidget(
        message: err.toString(),
        onRetry: () => ref.invalidate(fleetTripsProvider),
      ),
      data: (trips) {
        if (trips.isEmpty) {
          return const EmptyStateWidget(
            icon: Icons.account_balance_wallet_outlined,
            title: 'No Trip P&L Data Yet',
            message: 'Completed and active trip margins will appear here.',
          );
        }

        return RefreshIndicator(
          onRefresh: () async => ref.invalidate(fleetTripsProvider),
          child: ListView.separated(
            padding: const EdgeInsets.fromLTRB(16, 12, 16, 110),
            itemCount: trips.length,
            separatorBuilder: (_, __) => const SizedBox(height: 10),
            itemBuilder: (_, idx) {
              final t = trips[idx];
              final rev = t.revenue ?? 0.0;
              final cost = t.plannedCost ?? 0.0;
              final pnl = rev - cost;
              final plate = t.vehicle?['registration_number']?.toString() ??
                  t.vehicle?['license_plate']?.toString() ??
                  'Unassigned';
              final drv = t.driver?['name']?.toString() ?? 'Unassigned';
              final pnlColor =
                  pnl >= 0 ? AppColors.statusGreen : AppColors.statusRed;

              return VahanCard(
                onTap: () => Navigator.of(context).push(
                  MaterialPageRoute(
                    builder: (_) => TripDetailScreen(trip: t),
                  ),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                      children: [
                        Text(
                          '$plate • ${t.tripId}',
                          style: const TextStyle(
                            fontWeight: FontWeight.w800,
                            fontSize: 13,
                            color: AppColors.primary,
                          ),
                        ),
                        VahanStatusBadge.semantic(t.status),
                      ],
                    ),
                    const SizedBox(height: 6),
                    Text(
                      '${t.originLocation ?? 'Origin'} → ${t.destinationLocation ?? 'Destination'}',
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(
                        fontWeight: FontWeight.w700,
                        fontSize: 15,
                      ),
                    ),
                    const SizedBox(height: 2),
                    Text(
                      drv,
                      style: Theme.of(context).textTheme.bodySmall,
                    ),
                    const SizedBox(height: 10),
                    Row(
                      children: [
                        Expanded(
                          child: _PnlMetric(
                            label: 'Freight',
                            value: fmt.format(rev),
                          ),
                        ),
                        Expanded(
                          child: _PnlMetric(
                            label: 'Est. Cost',
                            value: fmt.format(cost),
                          ),
                        ),
                        Expanded(
                          child: _PnlMetric(
                            label: 'Net P&L',
                            value: fmt.format(pnl),
                            valueColor: pnlColor,
                          ),
                        ),
                      ],
                    ),
                  ],
                ),
              );
            },
          ),
        );
      },
    );
  }
}

class _PnlMetric extends StatelessWidget {
  final String label;
  final String value;
  final Color? valueColor;

  const _PnlMetric({
    required this.label,
    required this.value,
    this.valueColor,
  });

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          label,
          style: Theme.of(context).textTheme.bodySmall?.copyWith(fontSize: 11),
        ),
        const SizedBox(height: 2),
        Text(
          value,
          style: TextStyle(
            fontWeight: FontWeight.w800,
            fontSize: 14,
            color: valueColor,
          ),
        ),
      ],
    );
  }
}
