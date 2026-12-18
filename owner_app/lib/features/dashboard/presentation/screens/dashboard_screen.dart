import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:google_maps_flutter/google_maps_flutter.dart';
import 'package:intl/intl.dart';
import '../../../../core/services/auth_service.dart';
import '../../../../core/storage/offline_cache_service.dart';
import '../../../../core/theme/app_colors.dart';
import '../../../../core/widgets/error_state_widget.dart';
import '../../../../core/widgets/skeleton_loader.dart';
import '../../../../core/widgets/vahan_components.dart';
import '../../../notifications/presentation/screens/notifications_screen.dart';
import '../../../tracking/data/tracking_repository.dart';
import '../../../tracking/presentation/providers/tracking_provider.dart';
import '../../data/dashboard_repository.dart';
import '../providers/dashboard_provider.dart';

class DashboardScreen extends ConsumerStatefulWidget {
  const DashboardScreen({super.key});

  @override
  ConsumerState<DashboardScreen> createState() => _DashboardScreenState();
}

class _DashboardScreenState extends ConsumerState<DashboardScreen> {
  GoogleMapController? _previewMapController;

  @override
  void dispose() {
    _previewMapController?.dispose();
    super.dispose();
  }

  String _greeting() {
    final hr = DateTime.now().hour;
    if (hr < 12) return 'Good morning';
    if (hr < 17) return 'Good afternoon';
    return 'Good evening';
  }

  String _formatINR(double amount) {
    final fmt = NumberFormat.compactCurrency(
      locale: 'en_IN',
      symbol: '₹',
      decimalDigits: amount >= 1000 ? 1 : 0,
    );
    return fmt.format(amount);
  }

  @override
  Widget build(BuildContext context) {
    final kpisAsync = ref.watch(dashboardKPIsProvider);
    final activityAsync = ref.watch(recentActivityProvider);
    final profileAsync = ref.watch(userProfileProvider);
    final locationsAsync = ref.watch(fleetLocationsProvider);
    final unreadAsync = ref.watch(unreadNotificationsCountProvider);
    final syncWarning = ref.watch(dashboardSyncWarningProvider);
    final isOffline = ref.watch(isOfflineModeProvider);

    final profile = profileAsync.valueOrNull;
    final companyName = profile?.companyName?.isNotEmpty == true
        ? profile!.companyName!
        : 'THE VAHAN Fleet';
    final ownerName = profile?.fullName ?? 'Owner';
    final todayStr = DateFormat('EEE, d MMM yyyy').format(DateTime.now());

    return Scaffold(
      body: RefreshIndicator(
        color: AppColors.primary,
        onRefresh: () async {
          ref.invalidate(dashboardKPIsProvider);
          ref.invalidate(recentActivityProvider);
          ref.invalidate(fleetLocationsProvider);
          ref.invalidate(unreadNotificationsCountProvider);
        },
        child: CustomScrollView(
          physics: const AlwaysScrollableScrollPhysics(),
          slivers: [
            // Personalized Enterprise Forest-Green Header
            SliverAppBar(
              expandedHeight: 152,
              floating: false,
              pinned: true,
              backgroundColor: AppColors.primary,
              foregroundColor: Colors.white,
              elevation: 0,
              flexibleSpace: FlexibleSpaceBar(
                background: Container(
                  decoration: const BoxDecoration(
                    gradient: LinearGradient(
                      colors: [AppColors.primaryDark, AppColors.primaryVibrant],
                      begin: Alignment.topLeft,
                      end: Alignment.bottomRight,
                    ),
                  ),
                  child: SafeArea(
                    child: Padding(
                      padding: const EdgeInsets.fromLTRB(16, 12, 16, 14),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        mainAxisAlignment: MainAxisAlignment.end,
                        children: [
                          Row(
                            children: [
                              Container(
                                padding: const EdgeInsets.all(8),
                                decoration: BoxDecoration(
                                  color: Colors.white.withValues(alpha: 0.16),
                                  borderRadius: BorderRadius.circular(12),
                                ),
                                child: const Icon(
                                  Icons.local_shipping_rounded,
                                  color: Colors.white,
                                  size: 20,
                                ),
                              ),
                              const SizedBox(width: 10),
                              Expanded(
                                child: Column(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    Text(
                                      companyName,
                                      maxLines: 1,
                                      overflow: TextOverflow.ellipsis,
                                      style: const TextStyle(
                                        color: Colors.white,
                                        fontSize: 16,
                                        fontWeight: FontWeight.w800,
                                      ),
                                    ),
                                    Text(
                                      '${_greeting()}, $ownerName • $todayStr',
                                      maxLines: 1,
                                      overflow: TextOverflow.ellipsis,
                                      style: const TextStyle(
                                        color: Colors.white70,
                                        fontSize: 12,
                                        fontWeight: FontWeight.w500,
                                      ),
                                    ),
                                  ],
                                ),
                              ),
                              _HeaderBell(
                                unreadCount: unreadAsync.valueOrNull ?? 0,
                                onTap: () => context.push('/notifications'),
                              ),
                              const SizedBox(width: 8),
                              InkWell(
                                onTap: () => context.go('/profile'),
                                borderRadius: BorderRadius.circular(20),
                                child: CircleAvatar(
                                  radius: 17,
                                  backgroundColor:
                                      Colors.white.withValues(alpha: 0.2),
                                  child: Text(
                                    ownerName.isNotEmpty
                                        ? ownerName[0].toUpperCase()
                                        : 'O',
                                    style: const TextStyle(
                                      color: Colors.white,
                                      fontWeight: FontWeight.w800,
                                    ),
                                  ),
                                ),
                              ),
                            ],
                          ),
                        ],
                      ),
                    ),
                  ),
                ),
              ),
              title: Text(
                companyName,
                style: const TextStyle(color: Colors.white, fontSize: 17),
              ),
            ),

            SliverPadding(
              padding: const EdgeInsets.fromLTRB(16, 14, 16, 100),
              sliver: SliverList(
                delegate: SliverChildListDelegate([
                  if (isOffline || syncWarning != null) ...[
                    Container(
                      margin: const EdgeInsets.only(bottom: 14),
                      padding: const EdgeInsets.symmetric(
                        horizontal: 12,
                        vertical: 10,
                      ),
                      decoration: BoxDecoration(
                        color: AppColors.warning.withValues(alpha: 0.12),
                        borderRadius: BorderRadius.circular(12),
                        border: Border.all(
                          color: AppColors.warning.withValues(alpha: 0.35),
                        ),
                      ),
                      child: Row(
                        children: [
                          const Icon(
                            Icons.cloud_off_rounded,
                            color: AppColors.warning,
                            size: 18,
                          ),
                          const SizedBox(width: 8),
                          Expanded(
                            child: Text(
                              syncWarning ?? 'Offline — displaying cached snapshot.',
                              style: const TextStyle(
                                fontSize: 12,
                                fontWeight: FontWeight.w600,
                                color: AppColors.warning,
                              ),
                            ),
                          ),
                        ],
                      ),
                    ),
                  ],

                  // Quick Actions Strip
                  Text(
                    'Quick Actions',
                    style: Theme.of(context).textTheme.titleMedium,
                  ),
                  const SizedBox(height: 10),
                  SizedBox(
                    height: 92,
                    child: ListView(
                      scrollDirection: Axis.horizontal,
                      children: [
                        _QuickActionTile(
                          icon: Icons.add_road_rounded,
                          label: 'Create Trip',
                          color: AppColors.primary,
                          onTap: () => context.push('/trips/create'),
                        ),
                        _QuickActionTile(
                          icon: Icons.local_shipping_outlined,
                          label: 'Add Vehicle',
                          color: AppColors.primaryVibrant,
                          onTap: () => context.push('/fleet/add-truck'),
                        ),
                        _QuickActionTile(
                          icon: Icons.person_add_alt_1_outlined,
                          label: 'Add Driver',
                          color: AppColors.info,
                          onTap: () => context.push('/fleet/add-driver'),
                        ),
                        _QuickActionTile(
                          icon: Icons.assignment_ind_outlined,
                          label: 'Assign Driver',
                          color: AppColors.charcoalMuted,
                          onTap: () => context.go('/fleet'),
                        ),
                        _QuickActionTile(
                          icon: Icons.receipt_long_outlined,
                          label: 'Record Expense',
                          color: AppColors.warning,
                          onTap: () => context.push('/finance/add-expense'),
                        ),
                        _QuickActionTile(
                          icon: Icons.local_gas_station_outlined,
                          label: 'Record Fuel',
                          color: AppColors.primaryDark,
                          onTap: () => context.push('/fuel'),
                        ),
                        _QuickActionTile(
                          icon: Icons.gps_fixed_rounded,
                          label: 'Live Tracking',
                          color: AppColors.statusBlue,
                          onTap: () => context.push('/tracking'),
                        ),
                      ],
                    ),
                  ),
                  const SizedBox(height: 18),

                  // Business & Operations Overview KPIs
                  kpisAsync.when(
                    loading: () => const Column(
                      children: [
                        SkeletonLoader(height: 110),
                        SizedBox(height: 12),
                        SkeletonLoader(height: 140),
                      ],
                    ),
                    error: (err, _) => ErrorStateWidget(
                      message: err.toString(),
                      onRetry: () => ref.invalidate(dashboardKPIsProvider),
                    ),
                    data: (kpis) => Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        _buildAttentionBanner(context, kpis),
                        const SizedBox(height: 14),
                        Row(
                          mainAxisAlignment: MainAxisAlignment.spaceBetween,
                          children: [
                            Text(
                              'Business Overview',
                              style: Theme.of(context).textTheme.titleMedium,
                            ),
                            TextButton(
                              onPressed: () => context.go('/intelligence'),
                              child: const Text('Full Analytics'),
                            ),
                          ],
                        ),
                        const SizedBox(height: 8),
                        GridView.count(
                          crossAxisCount: 2,
                          shrinkWrap: true,
                          physics: const NeverScrollableScrollPhysics(),
                          mainAxisSpacing: 10,
                          crossAxisSpacing: 10,
                          childAspectRatio: 1.38,
                          children: [
                            VahanKpiTile(
                              label: 'Total Vehicles',
                              value: '${kpis.totalVehicles}',
                              subtitle: '${kpis.totalActiveTrucks} active',
                              icon: Icons.local_shipping_rounded,
                              accentColor: AppColors.primary,
                              onTap: () => context.go('/fleet'),
                            ),
                            VahanKpiTile(
                              label: 'Available Vehicles',
                              value: '${kpis.availableVehicles}',
                              subtitle: '${kpis.maintenanceVehicles} in maintenance',
                              icon: Icons.check_circle_outline_rounded,
                              accentColor: AppColors.statusGreen,
                              onTap: () => context.go('/fleet'),
                            ),
                            VahanKpiTile(
                              label: 'Active Drivers',
                              value: '${kpis.totalActiveDrivers}',
                              subtitle: '${kpis.totalDrivers} total drivers',
                              icon: Icons.badge_outlined,
                              accentColor: AppColors.statusBlue,
                              onTap: () => context.go('/fleet?tab=drivers'),
                            ),
                            VahanKpiTile(
                              label: 'Ongoing Trips',
                              value: '${kpis.activeTrips}',
                              subtitle: '${kpis.completedTrips} completed (MTD)',
                              icon: Icons.route_rounded,
                              accentColor: AppColors.primaryVibrant,
                              onTap: () => context.push('/trips'),
                            ),
                            VahanKpiTile(
                              label: 'Pending Expenses',
                              value: '${kpis.pendingExpensesCount}',
                              subtitle: '${kpis.attentionRequired} alerts open',
                              icon: Icons.pending_actions_rounded,
                              accentColor: AppColors.statusAmber,
                              onTap: () => context.push('/finance'),
                            ),
                            VahanKpiTile(
                              label: 'Outstanding Payouts',
                              value: _formatINR(kpis.outstandingPayments),
                              subtitle: 'Tap to manage payments',
                              icon: Icons.payments_outlined,
                              accentColor: AppColors.statusRed,
                              onTap: () => context.push('/payments'),
                            ),
                          ],
                        ),
                        const SizedBox(height: 18),

                        // Financial Snapshot Card (Synchronized with /analytics/overview)
                        Text(
                          'Month-to-Date Financial Pulse',
                          style: Theme.of(context).textTheme.titleMedium,
                        ),
                        const SizedBox(height: 10),
                        VahanCard(
                          onTap: () => context.go('/intelligence'),
                          child: Row(
                            children: [
                              Expanded(
                                child: _FinanceCol(
                                  label: 'Revenue',
                                  value: _formatINR(kpis.monthlyRevenue),
                                  color: AppColors.statusGreen,
                                ),
                              ),
                              Container(
                                width: 1,
                                height: 38,
                                color: AppColors.lightBorder,
                              ),
                              Expanded(
                                child: _FinanceCol(
                                  label: 'Expenses',
                                  value: _formatINR(kpis.monthlyExpenses),
                                  color: AppColors.statusAmber,
                                ),
                              ),
                              Container(
                                width: 1,
                                height: 38,
                                color: AppColors.lightBorder,
                              ),
                              Expanded(
                                child: _FinanceCol(
                                  label: 'Net Profit',
                                  value: _formatINR(kpis.netProfit),
                                  color: kpis.netProfit >= 0
                                      ? AppColors.primary
                                      : AppColors.statusRed,
                                ),
                              ),
                            ],
                          ),
                        ),
                        const SizedBox(height: 18),

                        // Today's Operations Summary
                        Text(
                          "Today's Operations Health",
                          style: Theme.of(context).textTheme.titleMedium,
                        ),
                        const SizedBox(height: 10),
                        VahanCard(
                          child: Row(
                            mainAxisAlignment: MainAxisAlignment.spaceAround,
                            children: [
                              _OpsStat(
                                label: 'Delayed Trips',
                                value: '${kpis.delayedTrips}',
                                color: kpis.delayedTrips > 0
                                    ? AppColors.statusAmber
                                    : AppColors.statusGreen,
                                onTap: () => context.push('/trips'),
                              ),
                              _OpsStat(
                                label: 'GPS Offline',
                                value: '${kpis.gpsIssueVehicles}',
                                color: kpis.gpsIssueVehicles > 0
                                    ? AppColors.statusRed
                                    : AppColors.statusGreen,
                                onTap: () => context.push('/tracking'),
                              ),
                              _OpsStat(
                                label: 'Maintenance',
                                value: '${kpis.maintenanceVehicles}',
                                color: AppColors.statusBlue,
                                onTap: () => context.push('/maintenance'),
                              ),
                            ],
                          ),
                        ),
                      ],
                    ),
                  ),

                  const SizedBox(height: 18),

                  // Live Fleet Telemetry Preview (Never fabricates GPS coordinates!)
                  Row(
                    mainAxisAlignment: MainAxisAlignment.spaceBetween,
                    children: [
                      Text(
                        'Live Fleet Telemetry',
                        style: Theme.of(context).textTheme.titleMedium,
                      ),
                      TextButton(
                        onPressed: () => context.push('/tracking'),
                        child: const Text('Full Live Map'),
                      ),
                    ],
                  ),
                  const SizedBox(height: 8),
                  locationsAsync.when(
                    loading: () => const SkeletonLoader(height: 180),
                    error: (e, _) => VahanCard(
                      child: Row(
                        children: [
                          const Icon(Icons.gps_off_rounded, color: AppColors.warning),
                          const SizedBox(width: 10),
                          Expanded(
                            child: Text(
                              'Live tracking unavailable: $e',
                              style: Theme.of(context).textTheme.bodySmall,
                            ),
                          ),
                          TextButton(
                            onPressed: () => ref.invalidate(fleetLocationsProvider),
                            child: const Text('Retry'),
                          ),
                        ],
                      ),
                    ),
                    data: (locs) => _buildTelemetryPreview(context, locs),
                  ),

                  const SizedBox(height: 18),

                  // Recent Activity Feed
                  Row(
                    mainAxisAlignment: MainAxisAlignment.spaceBetween,
                    children: [
                      Text(
                        'Recent Fleet Activity',
                        style: Theme.of(context).textTheme.titleMedium,
                      ),
                      TextButton(
                        onPressed: () => context.push('/notifications'),
                        child: const Text('View Alerts'),
                      ),
                    ],
                  ),
                  const SizedBox(height: 8),
                  activityAsync.when(
                    loading: () => const SkeletonLoader(height: 140),
                    error: (e, _) => ErrorStateWidget(
                      message: e.toString(),
                      onRetry: () => ref.invalidate(recentActivityProvider),
                    ),
                    data: (items) {
                      if (items.isEmpty) {
                        return const VahanCard(
                          child: Center(
                            child: Padding(
                              padding: EdgeInsets.all(12),
                              child: Text('No recent activity tickets yet.'),
                            ),
                          ),
                        );
                      }
                      return Column(
                        children: items
                            .map(
                              (item) => Padding(
                                padding: const EdgeInsets.only(bottom: 10),
                                child: VahanCard(
                                  onTap: () => context.push('/support'),
                                  padding: const EdgeInsets.all(14),
                                  child: Row(
                                    children: [
                                      Expanded(
                                        child: Column(
                                          crossAxisAlignment:
                                              CrossAxisAlignment.start,
                                          children: [
                                            Text(
                                              item.title,
                                              maxLines: 1,
                                              overflow: TextOverflow.ellipsis,
                                              style: const TextStyle(
                                                fontWeight: FontWeight.w700,
                                                fontSize: 14,
                                              ),
                                            ),
                                            if (item.description.isNotEmpty) ...[
                                              const SizedBox(height: 3),
                                              Text(
                                                item.description,
                                                maxLines: 2,
                                                overflow: TextOverflow.ellipsis,
                                                style: Theme.of(context)
                                                    .textTheme
                                                    .bodySmall,
                                              ),
                                            ],
                                          ],
                                        ),
                                      ),
                                      const SizedBox(width: 8),
                                      VahanStatusBadge.semantic(item.status),
                                    ],
                                  ),
                                ),
                              ),
                            )
                            .toList(),
                      );
                    },
                  ),
                ]),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildAttentionBanner(BuildContext context, DashboardKPIs kpis) {
    final hasIssues = kpis.attentionRequired > 0 ||
        kpis.delayedTrips > 0 ||
        kpis.pendingExpensesCount > 0;
    final bg = hasIssues
        ? AppColors.warning.withValues(alpha: 0.10)
        : AppColors.success.withValues(alpha: 0.10);
    final fg = hasIssues ? AppColors.warning : AppColors.success;

    return VahanCard(
      backgroundColor: bg,
      borderColor: fg.withValues(alpha: 0.25),
      onTap: hasIssues ? () => context.push('/notifications') : null,
      padding: const EdgeInsets.all(14),
      child: Row(
        children: [
          Icon(
            hasIssues ? Icons.notifications_active_rounded : Icons.verified_rounded,
            color: fg,
            size: 22,
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  hasIssues
                      ? 'Action Required across Fleet'
                      : 'All Fleet Operations Healthy',
                  style: TextStyle(
                    fontWeight: FontWeight.w700,
                    fontSize: 14,
                    color: fg,
                  ),
                ),
                const SizedBox(height: 2),
                Text(
                  hasIssues
                      ? '${kpis.pendingExpensesCount} expenses, ${kpis.delayedTrips} delayed trips, ${kpis.attentionRequired} support tickets'
                      : 'No overdue escalations or blocked workflows right now.',
                  style: Theme.of(context).textTheme.bodySmall,
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildTelemetryPreview(
    BuildContext context,
    List<LiveDriverLocation> locs,
  ) {
    final validLocs = locs.where((l) => l.hasCoordinates).toList();
    if (validLocs.isEmpty) {
      return VahanCard(
        onTap: () => context.push('/tracking'),
        child: Row(
          children: [
            Container(
              padding: const EdgeInsets.all(10),
              decoration: BoxDecoration(
                color: AppColors.mutedGreen,
                borderRadius: BorderRadius.circular(12),
              ),
              child: const Icon(
                Icons.location_searching_rounded,
                color: AppColors.primary,
              ),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Text(
                    'No Live GPS Signals Yet',
                    style: TextStyle(fontWeight: FontWeight.w700, fontSize: 14),
                  ),
                  Text(
                    'Locations appear automatically once drivers or GPS hardware transmit coordinates.',
                    style: Theme.of(context).textTheme.bodySmall,
                  ),
                ],
              ),
            ),
          ],
        ),
      );
    }

    final first = validLocs.first;
    final markers = validLocs
        .map(
          (l) => Marker(
            markerId: MarkerId('dash_drv_${l.driverId}'),
            position: LatLng(l.latitude, l.longitude),
            infoWindow: InfoWindow(
              title: l.vehicleRegistration ?? l.driverName,
              snippet: l.freshnessLabel,
            ),
          ),
        )
        .toSet();

    return VahanCard(
      padding: EdgeInsets.zero,
      child: Column(
        children: [
          ClipRRect(
            borderRadius:
                const BorderRadius.vertical(top: Radius.circular(AppRadii.lg)),
            child: SizedBox(
              height: 170,
              child: GoogleMap(
                initialCameraPosition: CameraPosition(
                  target: LatLng(first.latitude, first.longitude),
                  zoom: validLocs.length == 1 ? 13 : 6,
                ),
                markers: markers,
                liteModeEnabled: false,
                myLocationButtonEnabled: false,
                zoomControlsEnabled: false,
                onMapCreated: (ctrl) => _previewMapController = ctrl,
              ),
            ),
          ),
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
            child: Row(
              children: [
                Text(
                  '${validLocs.length} vehicle(s) transmitting telemetry',
                  style: const TextStyle(
                    fontWeight: FontWeight.w600,
                    fontSize: 12,
                  ),
                ),
                const Spacer(),
                InkWell(
                  onTap: () {
                    _previewMapController?.animateCamera(
                      CameraUpdate.newLatLngZoom(
                        LatLng(first.latitude, first.longitude),
                        12,
                      ),
                    );
                    context.push('/tracking');
                  },
                  child: const Text(
                    'Open Live Console →',
                    style: TextStyle(
                      color: AppColors.primary,
                      fontWeight: FontWeight.w700,
                      fontSize: 12,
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
}

class _HeaderBell extends StatelessWidget {
  final int unreadCount;
  final VoidCallback onTap;

  const _HeaderBell({required this.unreadCount, required this.onTap});

  @override
  Widget build(BuildContext context) {
    return Stack(
      clipBehavior: Clip.none,
      children: [
        IconButton(
          onPressed: onTap,
          icon: const Icon(Icons.notifications_outlined, color: Colors.white),
          tooltip: 'Notifications',
        ),
        if (unreadCount > 0)
          Positioned(
            right: 6,
            top: 6,
            child: Container(
              padding: const EdgeInsets.symmetric(horizontal: 5, vertical: 1),
              decoration: BoxDecoration(
                color: AppColors.error,
                borderRadius: BorderRadius.circular(10),
              ),
              child: Text(
                unreadCount > 99 ? '99+' : '$unreadCount',
                style: const TextStyle(
                  color: Colors.white,
                  fontSize: 10,
                  fontWeight: FontWeight.w800,
                ),
              ),
            ),
          ),
      ],
    );
  }
}

class _QuickActionTile extends StatelessWidget {
  final IconData icon;
  final String label;
  final Color color;
  final VoidCallback onTap;

  const _QuickActionTile({
    required this.icon,
    required this.label,
    required this.color,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(right: 10),
      child: InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(16),
        child: Container(
          width: 88,
          padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 10),
          decoration: BoxDecoration(
            color: AppColors.lightSurface,
            borderRadius: BorderRadius.circular(16),
            border: Border.all(color: AppColors.lightBorder),
          ),
          child: Column(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              Container(
                padding: const EdgeInsets.all(8),
                decoration: BoxDecoration(
                  color: color.withValues(alpha: 0.12),
                  borderRadius: BorderRadius.circular(10),
                ),
                child: Icon(icon, color: color, size: 20),
              ),
              const SizedBox(height: 6),
              Text(
                label,
                maxLines: 2,
                textAlign: TextAlign.center,
                overflow: TextOverflow.ellipsis,
                style: const TextStyle(
                  fontSize: 11,
                  fontWeight: FontWeight.w600,
                  height: 1.15,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _FinanceCol extends StatelessWidget {
  final String label;
  final String value;
  final Color color;

  const _FinanceCol({
    required this.label,
    required this.value,
    required this.color,
  });

  @override
  Widget build(BuildContext context) {
    return Column(
      children: [
        Text(
          label,
          style: Theme.of(context).textTheme.bodySmall,
        ),
        const SizedBox(height: 4),
        Text(
          value,
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
          style: TextStyle(
            fontSize: 16,
            fontWeight: FontWeight.w800,
            color: color,
          ),
        ),
      ],
    );
  }
}

class _OpsStat extends StatelessWidget {
  final String label;
  final String value;
  final Color color;
  final VoidCallback onTap;

  const _OpsStat({
    required this.label,
    required this.value,
    required this.color,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    return InkWell(
      onTap: onTap,
      borderRadius: BorderRadius.circular(12),
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
        child: Column(
          children: [
            Text(
              value,
              style: TextStyle(
                fontSize: 20,
                fontWeight: FontWeight.w800,
                color: color,
              ),
            ),
            const SizedBox(height: 2),
            Text(
              label,
              style: Theme.of(context).textTheme.bodySmall,
            ),
          ],
        ),
      ),
    );
  }
}
