import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import '../../../../core/theme/app_colors.dart';
import '../../../../core/widgets/empty_state_widget.dart';
import '../../../../core/widgets/error_state_widget.dart';
import '../../../../core/widgets/skeleton_loader.dart';
import '../../../../core/widgets/vahan_components.dart';
import '../../../tracking/presentation/providers/tracking_provider.dart';
import '../../../tracking/presentation/screens/live_tracking_screen.dart';
import '../providers/trip_provider.dart';
import 'trip_detail_screen.dart';

class TripsScreen extends ConsumerStatefulWidget {
  const TripsScreen({super.key});

  @override
  ConsumerState<TripsScreen> createState() => _TripsScreenState();
}

class _TripsScreenState extends ConsumerState<TripsScreen> {
  final TextEditingController _searchController = TextEditingController();
  Timer? _debounce;
  bool _showMap = false;

  static const _statuses = [
    'ALL',
    'CREATED',
    'ASSIGNED',
    'ACCEPTED',
    'IN_PROGRESS',
    'PAUSED',
    'DELAYED',
    'COMPLETED',
    'CANCELLED',
  ];

  @override
  void dispose() {
    _searchController.dispose();
    _debounce?.cancel();
    super.dispose();
  }

  void _showFilterSheet() {
    final current = ref.read(tripStatusProvider);
    showModalBottomSheet(
      context: context,
      builder: (ctx) => SafeArea(
        child: Padding(
          padding: const EdgeInsets.all(20),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                'Filter Trips by Lifecycle Status',
                style: Theme.of(context).textTheme.titleMedium,
              ),
              const SizedBox(height: 12),
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: _statuses.map((s) {
                  return ChoiceChip(
                    label: Text(s.replaceAll('_', ' ')),
                    selected: current == s,
                    selectedColor: AppColors.mutedGreen,
                    onSelected: (_) {
                      ref.read(tripStatusProvider.notifier).state = s;
                      Navigator.of(ctx).pop();
                    },
                  );
                }).toList(),
              ),
            ],
          ),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final tripsAsync = ref.watch(fleetTripsProvider);
    final selectedStatus = ref.watch(tripStatusProvider);

    return Scaffold(
      appBar: AppBar(
        title: const Text('Trips'),
        actions: [
          TextButton.icon(
            onPressed: () => context.push('/trips/create'),
            icon: const Icon(Icons.add_rounded, size: 18),
            label: const Text(
              '+ Schedule Trip',
              style: TextStyle(fontWeight: FontWeight.w700),
            ),
          ),
          if (!_showMap)
            IconButton(
              icon: Icon(
                Icons.tune_rounded,
                color: selectedStatus != 'ALL' ? AppColors.primary : null,
              ),
              onPressed: _showFilterSheet,
            ),
          IconButton(
            icon: const Icon(Icons.refresh_rounded),
            onPressed: () {
              if (_showMap) {
                ref.invalidate(fleetLocationsProvider);
              } else {
                ref.invalidate(fleetTripsProvider);
              }
            },
          ),
        ],
      ),
      body: Column(
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 10, 16, 6),
            child: Row(
              children: [
                Expanded(
                  child: SegmentedButton<bool>(
                    segments: const [
                      ButtonSegment<bool>(
                        value: false,
                        icon: Icon(Icons.view_list_rounded, size: 18),
                        label: Text('List'),
                      ),
                      ButtonSegment<bool>(
                        value: true,
                        icon: Icon(Icons.map_rounded, size: 18),
                        label: Text('Map'),
                      ),
                    ],
                    selected: <bool>{_showMap},
                    onSelectionChanged: (sel) {
                      setState(() => _showMap = sel.first);
                    },
                  ),
                ),
              ],
            ),
          ),
          if (_showMap)
            const Expanded(
              child: LiveTrackingScreen(embedded: true),
            )
          else ...[
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 6, 16, 8),
              child: VahanSearchFilterBar(
                controller: _searchController,
                hintText: 'Search trip ID, route, vehicle, or driver...',
                onChanged: (val) {
                  _debounce?.cancel();
                  _debounce = Timer(const Duration(milliseconds: 350), () {
                    if (mounted) {
                      ref.read(tripSearchProvider.notifier).state = val;
                    }
                  });
                },
                onClear: () => ref.read(tripSearchProvider.notifier).state = '',
              ),
            ),
            Expanded(
              child: tripsAsync.when(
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
                    return EmptyStateWidget(
                      icon: Icons.route_rounded,
                      title: 'No trips match your filter',
                      message: selectedStatus != 'ALL' ||
                              _searchController.text.isNotEmpty
                          ? 'Try clearing search or selecting ALL statuses.'
                          : 'Tap + Schedule Trip to dispatch your first load.',
                    );
                  }
                  return RefreshIndicator(
                    onRefresh: () async => ref.invalidate(fleetTripsProvider),
                    child: ListView.separated(
                      padding: const EdgeInsets.fromLTRB(16, 6, 16, 110),
                      itemCount: trips.length,
                      separatorBuilder: (_, __) => const SizedBox(height: 10),
                      itemBuilder: (_, index) {
                        final t = trips[index];
                        final plate =
                            t.vehicle?['registration_number']?.toString() ??
                                t.vehicle?['license_plate']?.toString() ??
                                'Unassigned Truck';
                        final drvName =
                            t.driver?['name']?.toString() ?? 'Unassigned Driver';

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
                                mainAxisAlignment:
                                    MainAxisAlignment.spaceBetween,
                                children: [
                                  Text(
                                    t.tripId,
                                    style: const TextStyle(
                                      fontWeight: FontWeight.w800,
                                      color: AppColors.primary,
                                      fontSize: 13,
                                    ),
                                  ),
                                  VahanStatusBadge.semantic(t.status),
                                ],
                              ),
                              const SizedBox(height: 8),
                              Row(
                                children: [
                                  Expanded(
                                    child: Text(
                                      '${t.originLocation ?? 'Origin'} → ${t.destinationLocation ?? 'Destination'}',
                                      maxLines: 2,
                                      overflow: TextOverflow.ellipsis,
                                      style: const TextStyle(
                                        fontWeight: FontWeight.w700,
                                        fontSize: 15,
                                      ),
                                    ),
                                  ),
                                ],
                              ),
                              const SizedBox(height: 8),
                              Row(
                                mainAxisAlignment:
                                    MainAxisAlignment.spaceBetween,
                                children: [
                                  Expanded(
                                    child: Text(
                                      '$plate • $drvName',
                                      maxLines: 1,
                                      overflow: TextOverflow.ellipsis,
                                      style:
                                          Theme.of(context).textTheme.bodySmall,
                                    ),
                                  ),
                                  if (t.revenue != null)
                                    Text(
                                      '₹${t.revenue!.toStringAsFixed(0)}',
                                      style: const TextStyle(
                                        fontWeight: FontWeight.w800,
                                        color: AppColors.statusGreen,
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
              ),
            ),
          ],
        ],
      ),
    );
  }
}
