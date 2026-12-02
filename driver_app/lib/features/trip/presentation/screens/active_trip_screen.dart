import 'dart:async';
import 'dart:math' as math;
import 'package:connectivity_plus/connectivity_plus.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:geolocator/geolocator.dart';
import 'package:google_maps_flutter/google_maps_flutter.dart';
import 'package:url_launcher/url_launcher.dart';

import '../../../../core/config/theme/app_colors.dart';
import '../../../../core/utils/polyline_decoder.dart';
import '../../../../core/widgets/vahan_widgets.dart';
import '../../data/trip_repository.dart';
import '../providers/trip_providers.dart';

class ActiveTripScreen extends ConsumerStatefulWidget {
  const ActiveTripScreen({super.key, required this.tripId});
  final int tripId;

  @override
  ConsumerState<ActiveTripScreen> createState() => _ActiveTripScreenState();
}

class _ActiveTripScreenState extends ConsumerState<ActiveTripScreen> {
  LatLng? _origin;
  LatLng? _destination;
  String _distanceLeft = '-- km';
  String _eta = '-- min';
  List<LatLng> _routePoints = [];
  List<LatLng> _stops = [];
  int? _loadedRouteVersion;

  GoogleMapController? _mapController;
  Position? _currentPosition;
  Set<Marker> _markers = {};
  Set<Polyline> _polylines = {};

  StreamSubscription<Position>? _positionSubscription;
  StreamSubscription<List<ConnectivityResult>>? _connectivitySubscription;
  bool _isOffline = false;

  @override
  void initState() {
    super.initState();
    _setupPositionStream();
    _checkConnectivity();
  }

  void _checkConnectivity() {
    _connectivitySubscription = Connectivity().onConnectivityChanged.listen((results) {
      if (!mounted) return;
      final isConnected = results.any((r) => r != ConnectivityResult.none);
      setState(() => _isOffline = !isConnected);
    });
  }

  Future<void> _setupPositionStream() async {
    try {
      final lastKnown = await Geolocator.getLastKnownPosition();
      if (lastKnown != null && mounted) {
        setState(() {
          _currentPosition = lastKnown;
          _recomputeLiveEtaAndMarkers();
        });
      }

      _positionSubscription =
          Geolocator.getPositionStream(
            locationSettings: const LocationSettings(accuracy: LocationAccuracy.high, distanceFilter: 15),
          ).listen((Position position) {
            if (!mounted) return;
            setState(() {
              _currentPosition = position;
              _recomputeLiveEtaAndMarkers();
            });
            _mapController?.animateCamera(CameraUpdate.newLatLng(LatLng(position.latitude, position.longitude)));
          });
    } catch (e) {
      debugPrint('Position stream setup skipped: $e');
    }
  }

  double _haversineKm(double lat1, double lon1, double lat2, double lon2) {
    const r = 6371.0;
    final dLat = (lat2 - lat1) * math.pi / 180.0;
    final dLon = (lon2 - lon1) * math.pi / 180.0;
    final a =
        math.sin(dLat / 2) * math.sin(dLat / 2) +
        math.cos(lat1 * math.pi / 180.0) * math.cos(lat2 * math.pi / 180.0) * math.sin(dLon / 2) * math.sin(dLon / 2);
    final c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a));
    return r * c;
  }

  void _recomputeLiveEtaAndMarkers() {
    if (_currentPosition != null && _destination != null) {
      final remainingKm = _haversineKm(
        _currentPosition!.latitude,
        _currentPosition!.longitude,
        _destination!.latitude,
        _destination!.longitude,
      );
      _distanceLeft = '${remainingKm.toStringAsFixed(1)} km';
      final speedKmh = (_currentPosition!.speed > 3.0) ? _currentPosition!.speed * 3.6 : 40.0;
      final mins = (remainingKm / speedKmh * 60).round();
      _eta = '$mins min';
    }
    _updateMarkers();
  }

  void _updateMarkers() {
    _markers = {
      if (_origin != null)
        Marker(
          markerId: const MarkerId('origin'),
          position: _origin!,
          icon: BitmapDescriptor.defaultMarkerWithHue(BitmapDescriptor.hueGreen),
          infoWindow: const InfoWindow(title: 'Pickup Location'),
        ),
      for (int i = 0; i < _stops.length; i++)
        Marker(
          markerId: MarkerId('stop_$i'),
          position: _stops[i],
          icon: BitmapDescriptor.defaultMarkerWithHue(BitmapDescriptor.hueOrange),
          infoWindow: InfoWindow(title: 'Waypoint ${i + 1}'),
        ),
      if (_destination != null)
        Marker(
          markerId: const MarkerId('destination'),
          position: _destination!,
          icon: BitmapDescriptor.defaultMarkerWithHue(BitmapDescriptor.hueRed),
          infoWindow: const InfoWindow(title: 'Destination'),
        ),
      if (_currentPosition != null)
        Marker(
          markerId: const MarkerId('current'),
          position: LatLng(_currentPosition!.latitude, _currentPosition!.longitude),
          icon: BitmapDescriptor.defaultMarkerWithHue(BitmapDescriptor.hueAzure),
          infoWindow: const InfoWindow(title: 'Live Driver Position'),
        ),
    };

    if (_routePoints.isNotEmpty) {
      _polylines = {
        Polyline(
          polylineId: const PolylineId('approved_route'),
          points: _routePoints,
          color: AppColors.primaryDark,
          width: 5,
        ),
      };
    } else if (_origin != null && _destination != null) {
      _polylines = {
        Polyline(
          polylineId: const PolylineId('route_direct'),
          points: [
            if (_currentPosition != null) LatLng(_currentPosition!.latitude, _currentPosition!.longitude) else _origin!,
            ..._stops,
            _destination!,
          ],
          color: AppColors.info,
          width: 4,
        ),
      };
    }
  }

  Future<void> _hydrateRouteData(Map<String, dynamic> trip) async {
    final routeVersion = trip['approved_route_version_id'] as int?;
    if (_loadedRouteVersion == routeVersion && _origin != null) return;
    _loadedRouteVersion = routeVersion;

    final oLat = (trip['origin_lat'] as num?)?.toDouble();
    final oLng = (trip['origin_lng'] as num?)?.toDouble();
    final dLat = (trip['destination_lat'] as num?)?.toDouble();
    final dLng = (trip['destination_lng'] as num?)?.toDouble();

    _origin = (oLat != null && oLng != null) ? LatLng(oLat, oLng) : null;
    _destination = (dLat != null && dLng != null) ? LatLng(dLat, dLng) : null;

    if (trip['distance_remaining_km'] != null) {
      _distanceLeft = '${trip['distance_remaining_km']} km';
    } else if (trip['route_distance_km'] != null) {
      _distanceLeft = '${trip['route_distance_km']} km';
    }
    if (trip['eta_minutes'] != null) {
      _eta = '${trip['eta_minutes']} min';
    } else if (trip['route_duration_hours'] != null) {
      _eta = '${((trip['route_duration_hours'] as num) * 60).round()} min';
    }

    String? polylineStr = trip['route_polyline']?.toString();
    final stopsList = <LatLng>[];
    if (trip['stops'] is List) {
      for (final s in (trip['stops'] as List)) {
        if (s is Map && s['lat'] != null && s['lng'] != null) {
          stopsList.add(LatLng((s['lat'] as num).toDouble(), (s['lng'] as num).toDouble()));
        }
      }
    }

    final activeRoute = await ref.read(tripRepositoryProvider).getActiveRoute(widget.tripId);
    if (activeRoute != null && activeRoute['route_polyline'] != null) {
      polylineStr = activeRoute['route_polyline'].toString();
    }

    if (polylineStr != null && polylineStr.isNotEmpty) {
      try {
        _routePoints = decodePolyline(polylineStr);
      } catch (_) {}
    }
    _stops = stopsList;

    if (mounted) {
      setState(() => _recomputeLiveEtaAndMarkers());
    }
  }

  @override
  void dispose() {
    _positionSubscription?.cancel();
    _connectivitySubscription?.cancel();
    super.dispose();
  }

  Future<void> _launchExternalGoogleMaps() async {
    if (_destination == null) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Destination coordinates unavailable for this trip.'),
          backgroundColor: AppColors.error,
        ),
      );
      return;
    }

    final originParam = _currentPosition != null
        ? '&origin=${_currentPosition!.latitude},${_currentPosition!.longitude}'
        : '';
    final googleMapsUrl = Uri.parse(
      'https://www.google.com/maps/dir/?api=1$originParam&destination=${_destination!.latitude},${_destination!.longitude}&travelmode=driving',
    );
    if (await canLaunchUrl(googleMapsUrl)) {
      await launchUrl(googleMapsUrl, mode: LaunchMode.externalApplication);
    } else if (mounted) {
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(const SnackBar(content: Text('Could not launch external Google Maps navigation')));
    }
  }

  Future<void> _showObstructionReportDialog() async {
    String selectedReason = 'ROAD_CLOSED';
    final notesController = TextEditingController();
    bool isSubmitting = false;

    const reasons = [
      {'value': 'ROAD_CLOSED', 'label': 'Road Closed / Construction'},
      {'value': 'TRAFFIC_CONGESTION', 'label': 'Heavy Traffic / Checkpoint'},
      {'value': 'POLICE_DIVERSION', 'label': 'Traffic Police Diversion'},
      {'value': 'ACCIDENT_AHEAD', 'label': 'Accident Ahead'},
      {'value': 'VEHICLE_ISSUE', 'label': 'Vehicle Issue / Breakdown'},
      {'value': 'OTHER', 'label': 'Other Operational Reason'},
    ];

    await showDialog(
      context: context,
      barrierDismissible: !isSubmitting,
      builder: (dialogCtx) => StatefulBuilder(
        builder: (ctx, setDialogState) => AlertDialog(
          title: const Row(
            children: [
              Icon(Icons.report_problem, color: AppColors.warning),
              SizedBox(width: 8),
              Expanded(child: Text('Report Obstruction / Detour', style: TextStyle(fontSize: 16))),
            ],
          ),
          content: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text(
                  'Select the reason for an alternate path to notify dispatch and recalculate route.',
                  style: TextStyle(fontSize: 13, color: AppColors.coolGray),
                ),
                const SizedBox(height: 14),
                DropdownButtonFormField<String>(
                  initialValue: selectedReason,
                  isExpanded: true,
                  decoration: const InputDecoration(labelText: 'Reason Category'),
                  items: reasons.map((r) => DropdownMenuItem(value: r['value'], child: Text(r['label']!))).toList(),
                  onChanged: (val) {
                    if (val != null) setDialogState(() => selectedReason = val);
                  },
                ),
                const SizedBox(height: 12),
                TextField(
                  controller: notesController,
                  maxLines: 2,
                  decoration: const InputDecoration(
                    labelText: 'Notes (Optional)',
                    hintText: 'e.g. Bridge closed, taking bypass road',
                  ),
                ),
              ],
            ),
          ),
          actions: [
            TextButton(onPressed: isSubmitting ? null : () => Navigator.pop(dialogCtx), child: const Text('Cancel')),
            ElevatedButton(
              onPressed: isSubmitting
                  ? null
                  : () async {
                      setDialogState(() => isSubmitting = true);
                      try {
                        await ref
                            .read(tripRepositoryProvider)
                            .reportDeviationExplanation(
                              widget.tripId,
                              reason: selectedReason,
                              notes: notesController.text.trim(),
                              currentLat: _currentPosition?.latitude,
                              currentLng: _currentPosition?.longitude,
                            );
                        if (dialogCtx.mounted) Navigator.pop(dialogCtx);
                        if (mounted) {
                          _loadedRouteVersion = null;
                          ref.invalidate(singleTripProvider(widget.tripId.toString()));
                          ScaffoldMessenger.of(context).showSnackBar(
                            const SnackBar(
                              backgroundColor: AppColors.success,
                              content: Text('Obstruction reported & dispatch notified.'),
                            ),
                          );
                        }
                      } catch (err) {
                        if (ctx.mounted) {
                          setDialogState(() => isSubmitting = false);
                        }
                        if (mounted) {
                          ScaffoldMessenger.of(
                            context,
                          ).showSnackBar(SnackBar(backgroundColor: AppColors.error, content: Text('Failed: $err')));
                        }
                      }
                    },
              child: isSubmitting
                  ? const SizedBox(
                      width: 16,
                      height: 16,
                      child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white),
                    )
                  : const Text('Submit'),
            ),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final tripAsync = ref.watch(singleTripProvider(widget.tripId.toString()));

    return tripAsync.when(
      loading: () => Scaffold(
        appBar: VahanAppHeader(title: 'Live Navigation — #${widget.tripId}', showBack: true),
        body: const LoadingState(message: 'Loading approved route...'),
      ),
      error: (err, _) => Scaffold(
        appBar: VahanAppHeader(title: 'Live Navigation — #${widget.tripId}', showBack: true),
        body: ErrorState(
          message: err.toString().replaceFirst('Exception: ', ''),
          onRetry: () => ref.invalidate(singleTripProvider(widget.tripId.toString())),
        ),
      ),
      data: (trip) {
        WidgetsBinding.instance.addPostFrameCallback((_) => _hydrateRouteData(trip));

        final routeStatus = trip['route_status']?.toString() ?? 'APPROVED';
        final isDeviated = routeStatus == 'DEVIATION_SUSPECTED' || routeStatus == 'DEVIATION_CONFIRMED';
        final mapTarget = _currentPosition != null
            ? LatLng(_currentPosition!.latitude, _currentPosition!.longitude)
            : (_destination ?? _origin);

        return Scaffold(
          appBar: VahanAppHeader(
            title: 'Trip #${widget.tripId} Navigation',
            showBack: true,
            actions: [
              IconButton(
                icon: const Icon(Icons.directions_rounded),
                tooltip: 'Turn-by-Turn in Google Maps',
                onPressed: _destination != null ? _launchExternalGoogleMaps : null,
              ),
            ],
          ),
          body: Stack(
            children: [
              if (mapTarget != null)
                GoogleMap(
                  initialCameraPosition: CameraPosition(target: mapTarget, zoom: 11.5),
                  markers: _markers,
                  polylines: _polylines,
                  myLocationEnabled: true,
                  myLocationButtonEnabled: true,
                  compassEnabled: true,
                  mapToolbarEnabled: false,
                  onMapCreated: (controller) {
                    _mapController = controller;
                    _updateMarkers();
                  },
                )
              else
                const EmptyState(
                  icon: Icons.location_off_rounded,
                  title: 'Coordinates Unavailable',
                  subtitle: 'Route coordinates have not been set by dispatch for this trip.',
                ),
              Positioned(
                top: 10,
                left: 12,
                right: 12,
                child: Column(
                  children: [
                    if (_isOffline)
                      const InformationCard(
                        margin: EdgeInsets.only(bottom: 8),
                        borderColor: AppColors.warning,
                        child: Row(
                          children: [
                            Icon(Icons.cloud_off, color: AppColors.warning, size: 18),
                            SizedBox(width: 8),
                            Expanded(
                              child: Text(
                                'Offline Mode: Cached route shown. GPS points will sync later.',
                                style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600),
                              ),
                            ),
                          ],
                        ),
                      ),
                    if (_destination == null)
                      const InformationCard(
                        margin: EdgeInsets.only(bottom: 8),
                        borderColor: AppColors.error,
                        child: Row(
                          children: [
                            Icon(Icons.warning_rounded, color: AppColors.error, size: 18),
                            SizedBox(width: 8),
                            Expanded(
                              child: Text(
                                'Destination coordinates missing — contact dispatch before starting navigation.',
                                style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: AppColors.error),
                              ),
                            ),
                          ],
                        ),
                      ),
                    if (isDeviated)
                      InformationCard(
                        borderColor: AppColors.error,
                        child: Row(
                          children: [
                            const Icon(Icons.warning_amber_rounded, color: AppColors.error),
                            const SizedBox(width: 8),
                            const Expanded(
                              child: Text(
                                'Off approved route corridor! Report detour if unavoidable.',
                                style: TextStyle(fontSize: 12.5, fontWeight: FontWeight.w700, color: AppColors.error),
                              ),
                            ),
                            TextButton(onPressed: _showObstructionReportDialog, child: const Text('Report')),
                          ],
                        ),
                      ),
                  ],
                ),
              ),
              Positioned(
                bottom: 20,
                left: 14,
                right: 14,
                child: InformationCard(
                  glass: true,
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Row(
                        mainAxisAlignment: MainAxisAlignment.spaceBetween,
                        children: [
                          Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              const Text('Remaining', style: TextStyle(fontSize: 11.5, color: AppColors.coolGray)),
                              Text(_distanceLeft, style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 16)),
                            ],
                          ),
                          StatusBadge.fromStatus(routeStatus, compact: true),
                          Column(
                            crossAxisAlignment: CrossAxisAlignment.end,
                            children: [
                              const Text('Live ETA', style: TextStyle(fontSize: 11.5, color: AppColors.coolGray)),
                              Text(
                                _eta,
                                style: const TextStyle(
                                  color: AppColors.primaryDark,
                                  fontWeight: FontWeight.w800,
                                  fontSize: 16,
                                ),
                              ),
                            ],
                          ),
                        ],
                      ),
                      const SizedBox(height: 12),
                      Row(
                        children: [
                          Expanded(
                            flex: 3,
                            child: PrimaryButton(
                              label: 'Turn-by-Turn Maps',
                              icon: Icons.navigation_rounded,
                              onPressed: _destination != null ? _launchExternalGoogleMaps : null,
                            ),
                          ),
                          const SizedBox(width: 10),
                          Expanded(
                            flex: 2,
                            child: SecondaryButton(
                              label: 'Detour',
                              icon: Icons.traffic_rounded,
                              color: AppColors.warning,
                              onPressed: _showObstructionReportDialog,
                            ),
                          ),
                        ],
                      ),
                    ],
                  ),
                ),
              ),
            ],
          ),
        );
      },
    );
  }
}
