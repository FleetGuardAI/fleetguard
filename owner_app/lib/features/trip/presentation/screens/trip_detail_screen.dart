import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:google_maps_flutter/google_maps_flutter.dart';
import 'package:url_launcher/url_launcher.dart';
import '../../../../core/network/api_client.dart';
import '../../../../core/theme/app_colors.dart';
import '../../../../core/utils/polyline_decoder.dart';
import '../../../../core/widgets/info_row.dart';
import '../../../../core/widgets/section_header.dart';
import '../../../../core/widgets/vahan_components.dart';
import '../../../fleet/presentation/providers/fleet_provider.dart';
import '../../data/trip_intelligence_models.dart';
import '../../data/trip_intelligence_repository.dart';
import '../../data/trip_repository.dart';
import '../providers/trip_provider.dart';
import '../widgets/live_trip_health_card.dart';
import '../widgets/post_trip_performance_card.dart';
import '../widgets/pre_trip_decision_card.dart';

class TripDetailScreen extends ConsumerStatefulWidget {
  final OwnerTrip trip;

  const TripDetailScreen({super.key, required this.trip});

  @override
  ConsumerState<TripDetailScreen> createState() => _TripDetailScreenState();
}

class _TripDetailScreenState extends ConsumerState<TripDetailScreen>
    with SingleTickerProviderStateMixin {
  late TabController _tabCtrl;
  late OwnerTrip _trip;

  PreTripIntelligenceResponse? _preIntel;
  LiveTripIntelligenceResponse? _liveIntel;
  PostTripIntelligenceResponse? _postIntel;
  bool _loadingIntel = false;

  Map<String, dynamic>? _activeRoute;
  List<dynamic> _deviations = [];
  List<dynamic> _routeVersions = [];
  List<dynamic> _locationTrail = [];
  Map<String, dynamic>? _verificationBundle;
  Map<String, dynamic>? _settlement;
  Map<String, dynamic>? _tripDocumentsBundle;
  bool _loadingExtras = false;
  bool _busy = false;
  String? _loadError;

  Set<Marker> _mapMarkers = {};
  Set<Polyline> _mapPolylines = {};
  LatLng? _mapCenter;

  @override
  void initState() {
    super.initState();
    _tabCtrl = TabController(length: 4, vsync: this);
    _trip = widget.trip;
    _reloadAll();
  }

  @override
  void dispose() {
    _tabCtrl.dispose();
    super.dispose();
  }

  Future<void> _reloadAll() async {
    setState(() {
      _loadingIntel = true;
      _loadingExtras = true;
      _loadError = null;
    });

    final tripRepo = ref.read(ownerTripRepositoryProvider);
    final intelRepo = ref.read(tripIntelligenceRepositoryProvider);

    try {
      final freshTrip = await tripRepo.getTripDetail(_trip.id);
      if (mounted) setState(() => _trip = freshTrip);
    } catch (_) {}

    // Intelligence fetch
    try {
      final st = _trip.status.toUpperCase();
      if (st == 'CREATED' || st == 'ASSIGNED') {
        final d = await intelRepo.getPreTripIntelligenceSnapshot(_trip.id);
        if (mounted) setState(() => _preIntel = d);
      } else if (st == 'IN_PROGRESS' || st == 'PAUSED' || st == 'DELAYED') {
        final d = await intelRepo.getLiveTripIntelligence(_trip.id);
        if (mounted) setState(() => _liveIntel = d);
      } else if (st == 'COMPLETED') {
        final d = await intelRepo.getTripIntelligence(_trip.id);
        if (mounted) setState(() => _postIntel = d);
      }
    } catch (_) {
      // Optional intelligence snapshot
    } finally {
      if (mounted) setState(() => _loadingIntel = false);
    }

    // Route, Deviations, Trail, Verification/POD & Settlement
    try {
      final results = await Future.wait([
        tripRepo.getActiveRoute(_trip.id).catchError((_) => <String, dynamic>{}),
        tripRepo.getDeviations(_trip.id).catchError((_) => <dynamic>[]),
        tripRepo.getRouteVersions(_trip.id).catchError((_) => <dynamic>[]),
        _trip.driverId != null
            ? tripRepo.getDriverLocations(_trip.driverId!)
            : Future.value(<dynamic>[]),
        tripRepo
            .getTripVerification(_trip.id)
            .catchError((_) => <String, dynamic>{}),
        tripRepo
            .getTripSettlement(_trip.id)
            .catchError((_) => <String, dynamic>{}),
        tripRepo
            .getTripDocuments(_trip.id)
            .catchError((_) => <String, dynamic>{}),
      ]);
      if (!mounted) return;
      setState(() {
        _activeRoute = results[0] as Map<String, dynamic>;
        _deviations = results[1] as List<dynamic>;
        _routeVersions = results[2] as List<dynamic>;
        _locationTrail = results[3] as List<dynamic>;
        _verificationBundle = results[4] as Map<String, dynamic>;
        _settlement = results[5] as Map<String, dynamic>;
        _tripDocumentsBundle = results[6] as Map<String, dynamic>;
      });
      _buildMapGeometry();
    } catch (e) {
      if (mounted) {
        setState(() => _loadError = ApiException.fromDio(e).message);
      }
    } finally {
      if (mounted) setState(() => _loadingExtras = false);
    }
  }

  void _buildMapGeometry() {
    final markers = <Marker>{};
    final polylines = <Polyline>{};
    LatLng? center;

    final activePoly = (_activeRoute?['polyline'] ?? _activeRoute?['route_polyline'])
        ?.toString()
        .trim();
    final polyStr = (activePoly != null && activePoly.isNotEmpty)
        ? activePoly
        : (_trip.routePolyline ?? '').trim();
    if (polyStr.isNotEmpty) {
      try {
        final decoded = decodePolyline(polyStr);
        if (decoded.isNotEmpty) {
          polylines.add(
            Polyline(
              polylineId: const PolylineId('active_route'),
              points: decoded,
              color: AppColors.primary,
              width: 4,
            ),
          );
          center = decoded[decoded.length ~/ 2];
        }
      } catch (_) {}
    }

    if (_trip.originLat != null && _trip.originLng != null) {
      final orig = LatLng(_trip.originLat!, _trip.originLng!);
      markers.add(
        Marker(
          markerId: const MarkerId('origin'),
          position: orig,
          icon: BitmapDescriptor.defaultMarkerWithHue(BitmapDescriptor.hueGreen),
          infoWindow: InfoWindow(title: 'Origin: ${_trip.originLocation ?? ''}'),
        ),
      );
      center ??= orig;
    }

    if (_trip.destinationLat != null && _trip.destinationLng != null) {
      final dest = LatLng(_trip.destinationLat!, _trip.destinationLng!);
      markers.add(
        Marker(
          markerId: const MarkerId('destination'),
          position: dest,
          icon: BitmapDescriptor.defaultMarkerWithHue(BitmapDescriptor.hueRed),
          infoWindow:
              InfoWindow(title: 'Destination: ${_trip.destinationLocation ?? ''}'),
        ),
      );
      center ??= dest;
    }

    final trailPts = <LatLng>[];
    for (final pt in _locationTrail) {
      if (pt is Map) {
        final lat = (pt['latitude'] ?? pt['lat']) as num?;
        final lng = (pt['longitude'] ?? pt['lng']) as num?;
        if (lat != null && lng != null) {
          trailPts.add(LatLng(lat.toDouble(), lng.toDouble()));
        }
      }
    }
    if (trailPts.isNotEmpty) {
      polylines.add(
        Polyline(
          polylineId: const PolylineId('gps_trail'),
          points: trailPts,
          color: AppColors.info,
          width: 4,
        ),
      );
      markers.add(
        Marker(
          markerId: const MarkerId('latest_driver_gps'),
          position: trailPts.last,
          icon: BitmapDescriptor.defaultMarkerWithHue(BitmapDescriptor.hueAzure),
          infoWindow: const InfoWindow(title: 'Latest Recorded GPS'),
        ),
      );
      center = trailPts.last;
    }

    if (mounted) {
      setState(() {
        _mapMarkers = markers;
        _mapPolylines = polylines;
        _mapCenter = center;
      });
    }
  }

  Future<void> _assignDriverVehicle() async {
    final drivers = await ref.read(driversProvider.future);
    final vehicles = await ref.read(vehiclesProvider.future);
    if (!mounted) return;

    int? selectedDriver = _trip.driverId;
    int? selectedVehicle = _trip.vehicleId;

    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDialogState) => AlertDialog(
          title: const Text('Assign Vehicle & Driver'),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              DropdownButtonFormField<int?>(
                value: selectedVehicle,
                decoration: const InputDecoration(labelText: 'Vehicle'),
                items: vehicles
                    .where((v) => v.status.toUpperCase() == 'ACTIVE')
                    .map((v) => DropdownMenuItem<int?>(
                          value: v.id,
                          child: Text(v.licensePlate),
                        ))
                    .toList(),
                onChanged: (v) => setDialogState(() => selectedVehicle = v),
              ),
              const SizedBox(height: 12),
              DropdownButtonFormField<int?>(
                value: selectedDriver,
                decoration: const InputDecoration(labelText: 'Driver'),
                items: drivers
                    .where((d) => d.status.toUpperCase() == 'ACTIVE')
                    .map((d) => DropdownMenuItem<int?>(
                          value: d.id,
                          child: Text(d.name),
                        ))
                    .toList(),
                onChanged: (v) => setDialogState(() => selectedDriver = v),
              ),
            ],
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.of(ctx).pop(false),
              child: const Text('Cancel'),
            ),
            ElevatedButton(
              onPressed: () => Navigator.of(ctx).pop(true),
              child: const Text('Save Assignment'),
            ),
          ],
        ),
      ),
    );
    if (ok != true) return;

    setState(() => _busy = true);
    try {
      await ref.read(ownerTripRepositoryProvider).patchTrip(_trip.id, {
        if (selectedVehicle != null) 'vehicle_id': selectedVehicle,
        if (selectedDriver != null) 'driver_id': selectedDriver,
        if (_trip.status.toUpperCase() == 'CREATED' && selectedDriver != null)
          'status': 'ASSIGNED',
      });
      ref.invalidate(fleetTripsProvider);
      await _reloadAll();
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Assignment synchronized to Driver App')),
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
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _transitionStatus(String nextStatus) async {
    if (nextStatus == 'CANCELLED') {
      final confirm = await showVahanConfirmDialog(
        context,
        title: 'Cancel Trip',
        message: 'Cancel ${_trip.tripId}? This notifies the assigned driver.',
        confirmLabel: 'Cancel Trip',
        confirmColor: AppColors.error,
      );
      if (!confirm) return;
      setState(() => _busy = true);
      try {
        await ref.read(ownerTripRepositoryProvider).cancelTrip(_trip.id);
        ref.invalidate(fleetTripsProvider);
        await _reloadAll();
      } catch (e) {
        if (mounted) {
          ScaffoldMessenger.of(context).showSnackBar(
            SnackBar(
              content: Text(ApiException.fromDio(e).message),
              backgroundColor: AppColors.error,
            ),
          );
        }
      } finally {
        if (mounted) setState(() => _busy = false);
      }
      return;
    }

    setState(() => _busy = true);
    try {
      await ref
          .read(ownerTripRepositoryProvider)
          .updateTripStatus(_trip.id, nextStatus);
      ref.invalidate(fleetTripsProvider);
      await _reloadAll();
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Trip moved to $nextStatus')),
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
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _shareConsigneeLink() async {
    setState(() => _busy = true);
    try {
      final res = await ref
          .read(ownerTripRepositoryProvider)
          .generateTrackingLink(_trip.id);
      final token = res['token']?.toString() ?? '';
      final url = 'https://fleetgaurd-delta.vercel.app/track/$token';
      await Clipboard.setData(ClipboardData(text: url));
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Live consignee tracking link copied')),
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
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _recalculateAndPickRoute() async {
    final double? lat = _mapCenter?.latitude ?? _trip.originLat;
    final double? lng = _mapCenter?.longitude ?? _trip.originLng;
    if (lat == null || lng == null) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text(
            'Cannot recalculate route: no GPS or origin coordinates available for this trip.',
          ),
          backgroundColor: AppColors.warning,
        ),
      );
      return;
    }

    setState(() => _busy = true);
    try {
      final res = await ref.read(ownerTripRepositoryProvider).recalculateRoute(
            _trip.id,
            currentLat: lat,
            currentLng: lng,
            reason: 'Owner route optimization',
          );
      final routes = res['routes'] is List ? res['routes'] as List : const [];
      if (!mounted) return;
      if (routes.isEmpty) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('No alternative routes returned.')),
        );
        return;
      }
      final pickedRoute = await showModalBottomSheet<Map<String, dynamic>>(
        context: context,
        builder: (ctx) => SafeArea(
          child: ListView(
            padding: const EdgeInsets.all(16),
            shrinkWrap: true,
            children: [
              Text(
                'Select Route to Approve & Push to Driver',
                style: Theme.of(context).textTheme.titleMedium,
              ),
              const SizedBox(height: 10),
              for (final r in routes.whereType<Map>())
                ListTile(
                  leading: const Icon(Icons.alt_route_rounded, color: AppColors.primary),
                  title: Text(r['summary']?.toString() ?? 'Route Option'),
                  subtitle: Text(
                    '${r['distance_km'] ?? '?'} km • ${r['duration_hours'] ?? '?'} hrs',
                  ),
                  onTap: () => Navigator.of(ctx).pop(Map<String, dynamic>.from(r)),
                ),
            ],
          ),
        ),
      );
      final pickedId =
          (pickedRoute?['id'] ?? pickedRoute?['route_id'])?.toString();
      if (pickedRoute != null && pickedId != null && pickedId.isNotEmpty) {
        await ref.read(ownerTripRepositoryProvider).approveRoute(
              _trip.id,
              routeId: pickedId,
              routeData: pickedRoute,
              reason: 'Owner approved',
            );
        await _reloadAll();
        if (mounted) {
          ScaffoldMessenger.of(context).showSnackBar(
            const SnackBar(content: Text('Approved route pushed to Driver App')),
          );
        }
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
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: Text(_trip.tripId),
        actions: [
          IconButton(
            icon: const Icon(Icons.share_outlined),
            tooltip: 'Copy Live Tracking Link',
            onPressed: _busy ? null : _shareConsigneeLink,
          ),
          IconButton(
            icon: const Icon(Icons.auto_awesome),
            tooltip: 'Trip Copilot',
            onPressed: () => context.push(
              '/copilot?contextType=trip&contextId=${_trip.id}&contextLabel=${Uri.encodeComponent(_trip.tripId)}',
            ),
          ),
          IconButton(
            icon: const Icon(Icons.refresh_rounded),
            onPressed: _reloadAll,
          ),
        ],
        bottom: TabBar(
          controller: _tabCtrl,
          isScrollable: true,
          tabAlignment: TabAlignment.start,
          labelColor: AppColors.primary,
          unselectedLabelColor: AppColors.coolGray,
          indicatorColor: AppColors.primary,
          tabs: const [
            Tab(text: 'Overview'),
            Tab(text: 'Route & GPS'),
            Tab(text: 'Docs & POD'),
            Tab(text: 'Settlement'),
          ],
        ),
      ),
      body: Column(
        children: [
          if (_busy) const LinearProgressIndicator(),
          if (_loadError != null)
            Padding(
              padding: const EdgeInsets.all(12),
              child: Text(
                _loadError!,
                style: const TextStyle(color: AppColors.error, fontSize: 12),
              ),
            ),
          Expanded(
            child: TabBarView(
              controller: _tabCtrl,
              children: [
                _buildOverviewTab(),
                _buildRouteGpsTab(),
                _buildPodTab(),
                _buildSettlementTab(),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildOverviewTab() {
    final statusUp = _trip.status.toUpperCase();
    final isTerminal = statusUp == 'COMPLETED' || statusUp == 'CANCELLED';
    final plate = _trip.vehicle?['registration_number']?.toString() ??
        _trip.vehicle?['license_plate']?.toString() ??
        'Unassigned';
    final driverName = _trip.driver?['name']?.toString() ?? 'Unassigned';

    return RefreshIndicator(
      onRefresh: _reloadAll,
      child: ListView(
        padding: const EdgeInsets.fromLTRB(16, 14, 16, 40),
        children: [
          VahanCard(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                  children: [
                    Expanded(
                      child: Text(
                        '${_trip.originLocation ?? 'Origin'} → ${_trip.destinationLocation ?? 'Dest'}',
                        style: Theme.of(context).textTheme.titleMedium,
                      ),
                    ),
                    VahanStatusBadge.semantic(_trip.status),
                  ],
                ),
                const SizedBox(height: 12),
                InfoRow(label: 'Assigned Vehicle', value: plate),
                InfoRow(label: 'Assigned Driver', value: driverName),
                InfoRow(label: 'Customer', value: _trip.customerName ?? '—'),
                InfoRow(
                  label: 'Cargo',
                  value:
                      '${_trip.cargoCategory ?? 'GENERAL'}${_trip.cargoWeight != null ? ' • ${_trip.cargoWeight} T' : ''}',
                ),
                InfoRow(
                  label: 'Planned Distance',
                  value: _trip.plannedDistance != null
                      ? '${_trip.plannedDistance} km'
                      : (_trip.routeDistanceKm != null ? '${_trip.routeDistanceKm} km' : '—'),
                ),
                if (_trip.instructions != null && _trip.instructions!.isNotEmpty)
                  InfoRow(label: 'Instructions', value: _trip.instructions!),
                if (!isTerminal) ...[
                  const SizedBox(height: 12),
                  Wrap(
                    spacing: 8,
                    runSpacing: 8,
                    children: [
                      OutlinedButton.icon(
                        onPressed: _busy ? null : _assignDriverVehicle,
                        icon: const Icon(Icons.assignment_ind_outlined, size: 16),
                        label: const Text('Assign / Reassign'),
                      ),
                      if (statusUp == 'CREATED' && _trip.driverId != null)
                        ElevatedButton(
                          onPressed:
                              _busy ? null : () => _transitionStatus('ASSIGNED'),
                          child: const Text('Dispatch to Driver'),
                        ),
                      if (statusUp == 'IN_PROGRESS')
                        OutlinedButton(
                          onPressed:
                              _busy ? null : () => _transitionStatus('PAUSED'),
                          child: const Text('Pause'),
                        ),
                      if (statusUp == 'PAUSED')
                        ElevatedButton(
                          onPressed:
                              _busy ? null : () => _transitionStatus('IN_PROGRESS'),
                          child: const Text('Resume'),
                        ),
                      OutlinedButton(
                        onPressed:
                            _busy ? null : () => _transitionStatus('CANCELLED'),
                        child: const Text('Cancel Trip',
                            style: TextStyle(color: AppColors.error)),
                      ),
                    ],
                  ),
                ],
              ],
            ),
          ),
          const SizedBox(height: 14),
          if (_loadingIntel)
            const Center(child: CircularProgressIndicator())
          else if (_preIntel != null)
            PreTripDecisionCard(data: _preIntel!)
          else if (_liveIntel != null)
            LiveTripHealthCard(data: _liveIntel!)
          else if (_postIntel != null)
            PostTripPerformanceCard(data: _postIntel!),
        ],
      ),
    );
  }

  Widget _buildRouteGpsTab() {
    return ListView(
      padding: const EdgeInsets.fromLTRB(16, 14, 16, 40),
      children: [
        if (_mapCenter != null)
          VahanCard(
            padding: EdgeInsets.zero,
            child: ClipRRect(
              borderRadius: BorderRadius.circular(AppRadii.lg),
              child: SizedBox(
                height: 240,
                child: GoogleMap(
                  initialCameraPosition:
                      CameraPosition(target: _mapCenter!, zoom: 9),
                  markers: _mapMarkers,
                  polylines: _mapPolylines,
                  myLocationButtonEnabled: false,
                ),
              ),
            ),
          )
        else
          VahanCard(
            child: Row(
              children: [
                const Icon(Icons.gps_off_rounded, color: AppColors.warning),
                const SizedBox(width: 10),
                Expanded(
                  child: Text(
                    'No GPS trail or geocoded route polyline recorded yet for this trip.',
                    style: Theme.of(context).textTheme.bodySmall,
                  ),
                ),
              ],
            ),
          ),
        const SizedBox(height: 12),
        Row(
          children: [
            Expanded(
              child: OutlinedButton.icon(
                onPressed: _busy ? null : _recalculateAndPickRoute,
                icon: const Icon(Icons.alt_route_rounded, size: 16),
                label: const Text('Optimize / Recalculate Route'),
              ),
            ),
          ],
        ),
        const SizedBox(height: 16),
        SectionHeader(title: 'Route Deviations (${_deviations.length})'),
        const SizedBox(height: 8),
        if (_deviations.isEmpty)
          const VahanCard(child: Text('No route deviation incidents recorded.'))
        else
          for (final dev in _deviations.whereType<Map>())
            Padding(
              padding: const EdgeInsets.only(bottom: 10),
              child: VahanCard(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                      children: [
                        Text(
                          dev['severity']?.toString() ?? 'DEVIATION',
                          style: const TextStyle(fontWeight: FontWeight.w700),
                        ),
                        VahanStatusBadge.semantic(
                          dev['status']?.toString() ?? 'OPEN',
                        ),
                      ],
                    ),
                    const SizedBox(height: 4),
                    Text(
                      dev['driver_explanation_notes']?.toString() ??
                          dev['reason']?.toString() ??
                          'Route deviation detected',
                      style: Theme.of(context).textTheme.bodySmall,
                    ),
                    if ((dev['status'] ?? '').toString().toUpperCase() !=
                        'RESOLVED') ...[
                      const SizedBox(height: 8),
                      Row(
                        children: [
                          OutlinedButton(
                            onPressed: _busy
                                ? null
                                : () async {
                                    final eid =
                                        (dev['event_id'] ?? dev['id']).toString();
                                    await ref
                                        .read(ownerTripRepositoryProvider)
                                        .acknowledgeDeviation(_trip.id, eid);
                                    await _reloadAll();
                                  },
                            child: const Text('Acknowledge'),
                          ),
                          const SizedBox(width: 8),
                          ElevatedButton(
                            onPressed: _busy
                                ? null
                                : () async {
                                    final notes = await showVahanReasonDialog(
                                      context,
                                      title: 'Resolve Deviation',
                                      label: 'Manager Resolution Notes *',
                                      confirmLabel: 'Resolve',
                                      confirmColor: AppColors.primary,
                                    );
                                    if (notes == null) return;
                                    final eid =
                                        (dev['event_id'] ?? dev['id']).toString();
                                    await ref
                                        .read(ownerTripRepositoryProvider)
                                        .resolveDeviation(
                                          _trip.id,
                                          eid,
                                          managerNotes: notes,
                                        );
                                    await _reloadAll();
                                  },
                            child: const Text('Resolve'),
                          ),
                        ],
                      ),
                    ],
                  ],
                ),
              ),
            ),
        const SizedBox(height: 12),
        Text(
          'Recorded GPS Trail Points: ${_locationTrail.length} • Route Versions: ${_routeVersions.length}',
          style: Theme.of(context).textTheme.bodySmall,
        ),
      ],
    );
  }

  Future<void> _generateTripPdf(String templateType, {bool forceRegenerate = false}) async {
    setState(() => _busy = true);
    try {
      final doc = await ref.read(ownerTripRepositoryProvider).generateTripDocument(
            _trip.id,
            templateType: templateType,
            forceRegenerate: forceRegenerate,
          );
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text('${doc['name'] ?? templateType} (v${doc['version'] ?? 1}) generated'),
          ),
        );
      }
      await _reloadAll();
      final url = doc['storage_path']?.toString();
      if (url != null && url.startsWith('http')) {
        await launchUrl(Uri.parse(url), mode: LaunchMode.externalApplication);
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
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _openDoc(Map<String, dynamic> doc) async {
    try {
      String? url = doc['storage_path']?.toString();
      if (url == null || !url.startsWith('http')) {
        final docId = doc['id']?.toString();
        if (docId == null || docId.isEmpty) return;
        setState(() => _busy = true);
        final detail = await ref.read(ownerTripRepositoryProvider).getDocumentDetail(docId);
        url = detail['storage_path']?.toString();
      }
      if (url != null && url.startsWith('http')) {
        await launchUrl(Uri.parse(url), mode: LaunchMode.externalApplication);
      } else if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Signed document URL is currently unavailable.')),
        );
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text(ApiException.fromDio(e).message), backgroundColor: AppColors.error),
        );
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Widget _buildPodTab() {
    if (_loadingExtras) {
      return const Center(child: CircularProgressIndicator());
    }
    final pod = _verificationBundle?['pod'] is Map
        ? Map<String, dynamic>.from(_verificationBundle!['pod'] as Map)
        : null;
    final readiness = _verificationBundle?['settlement_readiness'] is Map
        ? Map<String, dynamic>.from(
            _verificationBundle!['settlement_readiness'] as Map)
        : null;
    final docsList = _tripDocumentsBundle?['documents'] is List
        ? (_tripDocumentsBundle!['documents'] as List)
            .whereType<Map>()
            .map((e) => Map<String, dynamic>.from(e))
            .toList()
        : <Map<String, dynamic>>[];
    final lrNo = _tripDocumentsBundle?['lr_number']?.toString() ?? _trip.lrNumber;

    return ListView(
      padding: const EdgeInsets.fromLTRB(16, 14, 16, 40),
      children: [
        VahanCard(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  Expanded(
                    child: SectionHeader(
                      title: lrNo != null ? 'Trip Documents · $lrNo' : 'Trip Documents (${docsList.length})',
                    ),
                  ),
                  ElevatedButton.icon(
                    onPressed: _busy ? null : () => _generateTripPdf('LORRY_RECEIPT', forceRegenerate: lrNo != null),
                    icon: const Icon(Icons.picture_as_pdf_outlined, size: 16),
                    label: Text(lrNo != null ? 'Regenerate LR' : 'Generate LR'),
                  ),
                ],
              ),
              const SizedBox(height: 8),
              Wrap(
                spacing: 8,
                runSpacing: 6,
                children: [
                  OutlinedButton(
                    onPressed: _busy ? null : () => _generateTripPdf('DELIVERY_CHALLAN'),
                    child: const Text('Challan PDF'),
                  ),
                  OutlinedButton(
                    onPressed: _busy ? null : () => _generateTripPdf('FREIGHT_INVOICE'),
                    child: const Text('Freight Invoice'),
                  ),
                  OutlinedButton(
                    onPressed: _busy ? null : () => _generateTripPdf('TRIP_SUMMARY'),
                    child: const Text('Trip Summary'),
                  ),
                ],
              ),
              const SizedBox(height: 12),
              if (docsList.isEmpty)
                const Text('No documents linked to this trip yet.')
              else
                ...docsList.map((d) {
                  final title = (d['name'] ?? d['original_filename'] ?? 'Document').toString();
                  final cat = (d['category'] ?? '').toString();
                  final ver = d['version'] ?? 1;
                  final status = (d['document_status'] ?? d['verification_status'] ?? 'AVAILABLE').toString();
                  final docId = d['id']?.toString();
                  return ListTile(
                    contentPadding: EdgeInsets.zero,
                    leading: const Icon(Icons.description_outlined, color: AppColors.primary),
                    title: Text(title, style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 13)),
                    subtitle: Text('$cat · v$ver · $status', style: const TextStyle(fontSize: 11)),
                    trailing: docId != null && docId.isNotEmpty
                        ? IconButton(
                            icon: const Icon(Icons.open_in_new, size: 18),
                            onPressed: _busy ? null : () => _openDoc(d),
                          )
                        : null,
                  );
                }),
            ],
          ),
        ),
        const SizedBox(height: 14),
        if (readiness != null) ...[
          VahanCard(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                  children: [
                    const Text(
                      'Trip Verification & Settlement Readiness',
                      style: TextStyle(fontWeight: FontWeight.w700),
                    ),
                    VahanStatusBadge.semantic(
                      readiness['ready'] == true ? 'READY' : 'PENDING',
                    ),
                  ],
                ),
                if (readiness['missing_items'] is List &&
                    (readiness['missing_items'] as List).isNotEmpty) ...[
                  const SizedBox(height: 6),
                  Text(
                    'Missing: ${(readiness['missing_items'] as List).join(', ')}',
                    style: Theme.of(context).textTheme.bodySmall,
                  ),
                ],
              ],
            ),
          ),
          const SizedBox(height: 14),
        ],
        if (pod == null)
          const VahanCard(
            child: Padding(
              padding: EdgeInsets.all(12),
              child: Text('No Proof of Delivery (POD) submitted by driver yet.'),
            ),
          )
        else
          VahanCard(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const SectionHeader(title: 'Proof of Delivery'),
                const SizedBox(height: 10),
                InfoRow(
                  label: 'Receiver Name',
                  value: pod['receiver_name']?.toString() ?? '—',
                ),
                InfoRow(
                  label: 'Driver Remarks',
                  value: pod['remarks']?.toString() ?? '—',
                ),
                InfoRow(
                  label: 'Delivery Photos',
                  value: pod['photos'] is List
                      ? '${(pod['photos'] as List).length} attached'
                      : '0',
                ),
                if (pod['signature_url'] != null &&
                    pod['signature_url'].toString().startsWith('http')) ...[
                  const SizedBox(height: 12),
                  const Text('Receiver Signature',
                      style: TextStyle(fontWeight: FontWeight.w600, fontSize: 12)),
                  const SizedBox(height: 6),
                  ClipRRect(
                    borderRadius: BorderRadius.circular(12),
                    child: Image.network(
                      pod['signature_url'].toString(),
                      height: 140,
                      fit: BoxFit.contain,
                    ),
                  ),
                ],
              ],
            ),
          ),
      ],
    );
  }

  Widget _buildSettlementTab() {
    if (_loadingExtras) {
      return const Center(child: CircularProgressIndicator());
    }
    if (_settlement == null || _settlement!.isEmpty) {
      return const Center(child: Text('Settlement summary unavailable.'));
    }
    return ListView(
      padding: const EdgeInsets.fromLTRB(16, 14, 16, 40),
      children: [
        VahanCard(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const SectionHeader(title: 'Trip Financial Settlement'),
              const SizedBox(height: 10),
              InfoRow(
                label: 'Contracted Revenue',
                value: '₹${_settlement!['revenue'] ?? _trip.revenue ?? 0}',
              ),
              InfoRow(
                label: 'Customer Received',
                value: '₹${_settlement!['customer_received_total'] ?? 0}',
              ),
              InfoRow(
                label: 'Customer Receivable Balance',
                value: '₹${_settlement!['customer_receivable_balance'] ?? 0}',
              ),
              const Divider(),
              InfoRow(
                label: 'Approved Expenses',
                value: '₹${_settlement!['approved_expenses_total'] ?? 0}',
              ),
              InfoRow(
                label: 'Pending Expenses',
                value: '₹${_settlement!['pending_expenses_total'] ?? 0}',
              ),
              InfoRow(
                label: 'Driver Advances Disbursed',
                value: '₹${_settlement!['advance_disbursed_total'] ?? 0}',
              ),
              InfoRow(
                label: 'Net Driver Payable',
                value: '₹${_settlement!['net_driver_payable'] ?? 0}',
              ),
            ],
          ),
        ),
        const SizedBox(height: 12),
        ElevatedButton.icon(
          onPressed: () => context.push('/payments'),
          icon: const Icon(Icons.payments_outlined),
          label: const Text('Open Payments & Settlements'),
        ),
      ],
    );
  }
}
