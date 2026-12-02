import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../../core/config/theme/app_colors.dart';
import '../../../../core/widgets/vahan_widgets.dart';
import '../../../dashboard/presentation/providers/dashboard_providers.dart';

class TripListScreen extends ConsumerStatefulWidget {
  const TripListScreen({super.key});

  @override
  ConsumerState<TripListScreen> createState() => _TripListScreenState();
}

class _TripListScreenState extends ConsumerState<TripListScreen> with SingleTickerProviderStateMixin {
  late final TabController _tabController;
  final TextEditingController _searchCtrl = TextEditingController();
  String _statusFilter = 'ALL';
  String _query = '';

  @override
  void initState() {
    super.initState();
    _tabController = TabController(length: 2, vsync: this);
  }

  @override
  void dispose() {
    _tabController.dispose();
    _searchCtrl.dispose();
    super.dispose();
  }

  List<Map<String, dynamic>> _applyFilters(List<dynamic> raw) {
    return raw.whereType<Map>().map((e) => Map<String, dynamic>.from(e)).where((trip) {
      final status = (trip['status'] ?? '').toString().toUpperCase();
      if (_statusFilter != 'ALL' && status != _statusFilter) return false;
      if (_query.isNotEmpty) {
        final q = _query.toLowerCase();
        final matchesCode = (trip['trip_id'] ?? '').toString().toLowerCase().contains(q);
        final matchesOrigin = (trip['origin_location'] ?? '').toString().toLowerCase().contains(q);
        final matchesDest = (trip['destination_location'] ?? '').toString().toLowerCase().contains(q);
        if (!matchesCode && !matchesOrigin && !matchesDest) return false;
      }
      return true;
    }).toList();
  }

  @override
  Widget build(BuildContext context) {
    final todayAsync = ref.watch(todayTripsProvider);
    final historyAsync = ref.watch(tripHistoryProvider);

    return Scaffold(
      appBar: VahanAppHeader(
        title: 'My Trips',
        subtitle: 'Active assignments & completed history',
        actions: [
          IconButton(
            icon: const Icon(Icons.refresh_rounded),
            onPressed: () {
              ref.invalidate(todayTripsProvider);
              ref.invalidate(tripHistoryProvider);
            },
          ),
        ],
        bottom: TabBar(
          controller: _tabController,
          labelColor: AppColors.primaryDark,
          indicatorColor: AppColors.primary,
          tabs: const [
            Tab(text: 'Assigned & Active'),
            Tab(text: 'History'),
          ],
        ),
      ),
      body: Column(
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 12, 16, 8),
            child: VahanSearchBar(
              controller: _searchCtrl,
              hintText: 'Search by Trip ID, pickup or destination...',
              onChanged: (v) => setState(() => _query = v.trim()),
            ),
          ),
          FilterPanel(
            selectedValue: _statusFilter,
            onSelected: (v) => setState(() => _statusFilter = v),
            options: const [
              FilterOption(value: 'ALL', label: 'All'),
              FilterOption(value: 'ASSIGNED', label: 'Assigned'),
              FilterOption(value: 'ACCEPTED', label: 'Accepted'),
              FilterOption(value: 'IN_PROGRESS', label: 'In Progress'),
              FilterOption(value: 'PAUSED', label: 'Paused'),
              FilterOption(value: 'DELAYED', label: 'Delayed'),
              FilterOption(value: 'COMPLETED', label: 'Completed'),
            ],
          ),
          const SizedBox(height: 6),
          Expanded(
            child: TabBarView(
              controller: _tabController,
              children: [
                _buildTab(todayAsync, emptyTitle: 'No Active Trips', isHistory: false),
                _buildTab(historyAsync, emptyTitle: 'No Past Trips Yet', isHistory: true),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildTab(AsyncValue<List<dynamic>> asyncData, {required String emptyTitle, required bool isHistory}) {
    return asyncData.when(
      loading: () => const LoadingState(message: 'Loading trips...'),
      error: (err, _) => ErrorState(
        message: err.toString().replaceFirst('Exception: ', ''),
        onRetry: () => ref.invalidate(isHistory ? tripHistoryProvider : todayTripsProvider),
      ),
      data: (list) {
        final filtered = _applyFilters(list);
        if (filtered.isEmpty) {
          return EmptyState(
            icon: Icons.route_outlined,
            title: emptyTitle,
            subtitle: _query.isNotEmpty || _statusFilter != 'ALL'
                ? 'Try clearing your search or status filter.'
                : 'Trips dispatched to you will appear here automatically.',
          );
        }
        return RefreshIndicator(
          onRefresh: () async {
            ref.invalidate(isHistory ? tripHistoryProvider : todayTripsProvider);
          },
          child: ListView.builder(
            padding: const EdgeInsets.fromLTRB(16, 8, 16, 24),
            itemCount: filtered.length,
            itemBuilder: (_, idx) {
              final trip = filtered[idx];
              return TripCard(
                tripCode: trip['trip_id']?.toString() ?? 'TRIP-${trip['id']}',
                origin: trip['origin_location']?.toString() ?? 'Pickup',
                destination: trip['destination_location']?.toString() ?? 'Drop-off',
                status: trip['status']?.toString() ?? 'CREATED',
                distanceKm: ((trip['actual_distance'] ?? trip['planned_distance']) as num?)?.toDouble(),
                scheduleText: trip['planned_start_time']?.toString(),
                onTap: () => context.push('/trip/${trip['id']}'),
              );
            },
          ),
        );
      },
    );
  }
}
