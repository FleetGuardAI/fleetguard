import 'dart:async';
import 'dart:math' as math;
import 'package:flutter/foundation.dart';
import 'package:connectivity_plus/connectivity_plus.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter/services.dart';
import 'package:geolocator/geolocator.dart';
import 'package:google_maps_flutter/google_maps_flutter.dart';
import 'package:url_launcher/url_launcher.dart';

import '../../../../core/config/theme/app_colors.dart';
import '../../../../core/utils/polyline_decoder.dart';
import '../../../../core/utils/logger.dart';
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
  static const _mapsChannel = MethodChannel('com.fleetguard.driver/maps');

  LatLng? _origin;
  LatLng? _destination;
  String _distanceLeft = '-- km';
  String _eta = '-- min';
  List<LatLng> _routePoints = [];
  List<LatLng> _stops = [];
  int? _loadedRouteVersion;
  bool _tripInProgress = false;
  bool _routeUnavailable = false;

  GoogleMapController? _mapController;
  Position? _currentPosition;
  Set<Marker> _markers = {};
  Set<Polyline> _polylines = {};

  StreamSubscription<Position>? _positionSubscription;
  StreamSubscription<List<ConnectivityResult>>? _connectivitySubscription;
  bool _isOffline = false;
  bool _mapsApiKeyConfigured = false;
  bool _gpsUnavailable = true;
  bool _routeLoadInProgress = false;
  bool _hasLoadedRouteData = false;
  bool _locationServiceDisabled = false;
  LocationPermission? _locationPermission;

  bool get _canOpenExternalRoute =>
      _destination != null && (_currentPosition != null || _origin != null);

  @override
  void initState() {
    super.initState();
    _mapsApiKeyConfigured = defaultTargetPlatform != TargetPlatform.android;
    if (defaultTargetPlatform == TargetPlatform.android) {
      _checkMapsApiKey();
    }
    _setupPositionStream();
    _checkConnectivity();
  }

  Future<void> _checkMapsApiKey() async {
    try {
      final configured =
          await _mapsChannel.invokeMethod<bool>('isApiKeyConfigured') ?? false;
      if (mounted) setState(() => _mapsApiKeyConfigured = configured);
    } on PlatformException catch (error) {
      AppLogger.error('Failed to verify Google Maps configuration', error);
      if (mounted) setState(() => _mapsApiKeyConfigured = false);
    } on MissingPluginException catch (error) {
      AppLogger.error(
        'Google Maps configuration channel is unavailable',
        error,
      );
      if (mounted) setState(() => _mapsApiKeyConfigured = false);
    }
  }

  bool _isFreshPosition(Position position, {double maxAccuracyMeters = 100}) {
    final age = DateTime.now().toUtc().difference(position.timestamp.toUtc());
    return !position.isMocked &&
        position.latitude.isFinite &&
        position.longitude.isFinite &&
        position.accuracy.isFinite &&
        position.accuracy > 0 &&
        position.accuracy <= maxAccuracyMeters &&
        age >= const Duration(minutes: -1) &&
        age <= const Duration(minutes: 5) &&
        position.latitude >= -90 &&
        position.latitude <= 90 &&
        position.longitude >= -180 &&
        position.longitude <= 180;
  }

  void _applyPositionUpdate(Position position, {bool animateCamera = false}) {
    if (!mounted) return;
    if (!_isFreshPosition(position, maxAccuracyMeters: double.infinity)) return;

    final isCoarse = position.accuracy > 100;
    final hasFineCurrent =
        _currentPosition != null &&
        _isFreshPosition(_currentPosition!, maxAccuracyMeters: 100);
    if (isCoarse && hasFineCurrent) {
      return;
    }

    setState(() {
      _currentPosition = position;
      _gpsUnavailable = false;
      _locationServiceDisabled = false;
      _recomputeLiveEtaAndMarkers();
    });

    if (animateCamera) {
      _mapController?.animateCamera(
        CameraUpdate.newLatLng(
          LatLng(position.latitude, position.longitude),
        ),
      );
    }
  }

  void _checkConnectivity() {
    _connectivitySubscription = Connectivity().onConnectivityChanged.listen((
      results,
    ) {
      if (!mounted) return;
      final isConnected = results.any((r) => r != ConnectivityResult.none);
      setState(() => _isOffline = !isConnected);
    });
  }

  Future<void> _setupPositionStream() async {
    await _positionSubscription?.cancel();
    _positionSubscription = null;

    try {
      final serviceEnabled = await Geolocator.isLocationServiceEnabled();
      if (!serviceEnabled) {
        if (mounted) {
          setState(() {
            _locationServiceDisabled = true;
            _gpsUnavailable = true;
          });
        }
        return;
      }

      var permission = await Geolocator.checkPermission();
      if (permission == LocationPermission.denied) {
        permission = await Geolocator.requestPermission();
      }
      if (permission == LocationPermission.denied ||
          permission == LocationPermission.deniedForever) {
        if (mounted) {
          setState(() {
            _locationServiceDisabled = false;
            _locationPermission = permission;
            _gpsUnavailable = true;
          });
        }
        return;
      }

      if (mounted) {
        setState(() {
          _locationServiceDisabled = false;
          _locationPermission = permission;
        });
      }
    } catch (error, stackTrace) {
      AppLogger.error('Location permission/service check failed', error, stackTrace);
      if (mounted) setState(() => _gpsUnavailable = true);
      return;
    }

    try {
      final lastKnown = await Geolocator.getLastKnownPosition();
      if (lastKnown != null) {
        _applyPositionUpdate(lastKnown);
      }
    } catch (error) {
      AppLogger.warning('Last known navigation position unavailable: $error');
    }

    try {
      _positionSubscription =
          Geolocator.getPositionStream(
            locationSettings: const LocationSettings(
              accuracy: LocationAccuracy.high,
              distanceFilter: 15,
            ),
          ).listen(
            (Position position) {
              _applyPositionUpdate(position, animateCamera: true);
            },
            onError: (Object error, StackTrace stackTrace) {
              AppLogger.error(
                'Navigation GPS stream failed',
                error,
                stackTrace,
              );
              if (mounted) {
                setState(() {
                  _currentPosition = null;
                  _gpsUnavailable = true;
                  _recomputeLiveEtaAndMarkers();
                });
              }
            },
          );
    } catch (error, stackTrace) {
      AppLogger.error('Navigation GPS stream setup failed', error, stackTrace);
      if (mounted) setState(() => _gpsUnavailable = true);
    }
  }

  Future<void> _handleGpsAction() async {
    if (_locationServiceDisabled) {
      await Geolocator.openLocationSettings();
    } else if (_locationPermission == LocationPermission.deniedForever) {
      await Geolocator.openAppSettings();
    }
    if (mounted) {
      await _setupPositionStream();
    }
  }

  double _haversineKm(double lat1, double lon1, double lat2, double lon2) {
    const r = 6371.0;
    final dLat = (lat2 - lat1) * math.pi / 180.0;
    final dLon = (lon2 - lon1) * math.pi / 180.0;
    final a =
        math.sin(dLat / 2) * math.sin(dLat / 2) +
        math.cos(lat1 * math.pi / 180.0) *
            math.cos(lat2 * math.pi / 180.0) *
            math.sin(dLon / 2) *
            math.sin(dLon / 2);
    final c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a));
    return r * c;
  }

  void _recomputeLiveEtaAndMarkers() {
    if (_routePoints.length >= 2) {
      var remainingKm = 0.0;
      var nearestIndex = 0;
      if (_currentPosition != null) {
        var nearestDistance = double.infinity;
        for (var index = 0; index < _routePoints.length; index++) {
          final routePoint = _routePoints[index];
          final distance = _haversineKm(
        _currentPosition!.latitude,
        _currentPosition!.longitude,
            routePoint.latitude,
            routePoint.longitude,
      );
          if (distance < nearestDistance) {
            nearestDistance = distance;
            nearestIndex = index;
          }
        }
        remainingKm = nearestDistance;
      }
      for (var index = nearestIndex; index < _routePoints.length - 1; index++) {
        remainingKm += _haversineKm(
          _routePoints[index].latitude,
          _routePoints[index].longitude,
          _routePoints[index + 1].latitude,
          _routePoints[index + 1].longitude,
        );
      }
      _distanceLeft = '${remainingKm.toStringAsFixed(1)} km';
      final speedKmh = _currentPosition?.speed != null
          ? _currentPosition!.speed * 3.6
          : 0.0;
      _eta = speedKmh >= 3.0
          ? '${(remainingKm / speedKmh * 60).round()} min'
          : '-- min';
    } else {
      _distanceLeft = '-- km';
      _eta = '-- min';
    }
    _updateMarkers();
  }

  void _updateMarkers() {
    _markers = {
      if (_origin != null)
        Marker(
          markerId: const MarkerId('origin'),
          position: _origin!,
          icon: BitmapDescriptor.defaultMarkerWithHue(
            BitmapDescriptor.hueGreen,
          ),
          infoWindow: const InfoWindow(title: 'Pickup Location'),
        ),
      for (int i = 0; i < _stops.length; i++)
        Marker(
          markerId: MarkerId('stop_$i'),
          position: _stops[i],
          icon: BitmapDescriptor.defaultMarkerWithHue(
            BitmapDescriptor.hueOrange,
          ),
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
          position: LatLng(
            _currentPosition!.latitude,
            _currentPosition!.longitude,
          ),
          icon: BitmapDescriptor.defaultMarkerWithHue(
            BitmapDescriptor.hueAzure,
          ),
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
    } else {
      _polylines = {};
    }
  }

  Future<void> _hydrateRouteData(Map<String, dynamic> trip) async {
    final routeVersion = trip['approved_route_version_id'] as int?;
    if (_routeLoadInProgress ||
        (_hasLoadedRouteData && _loadedRouteVersion == routeVersion)) {
      return;
    }
    _routeLoadInProgress = true;
    try {
    _loadedRouteVersion = routeVersion;
      _tripInProgress =
          trip['status']?.toString().toUpperCase() == 'IN_PROGRESS';

    final oLat = (trip['origin_lat'] as num?)?.toDouble();
    final oLng = (trip['origin_lng'] as num?)?.toDouble();
    final dLat = (trip['destination_lat'] as num?)?.toDouble();
    final dLng = (trip['destination_lng'] as num?)?.toDouble();

      _origin =
          oLat != null &&
              oLng != null &&
              oLat >= -90 &&
              oLat <= 90 &&
              oLng >= -180 &&
              oLng <= 180
          ? LatLng(oLat, oLng)
          : null;
      _destination =
          dLat != null &&
              dLng != null &&
              dLat >= -90 &&
              dLat <= 90 &&
              dLng >= -180 &&
              dLng <= 180
          ? LatLng(dLat, dLng)
          : null;

    if (trip['distance_remaining_km'] != null) {
      _distanceLeft = '${trip['distance_remaining_km']} km';
    }

    String? polylineStr = trip['route_polyline']?.toString();
    final stopsList = <LatLng>[];
    if (trip['stops'] is List) {
      for (final s in (trip['stops'] as List)) {
          if (s is Map && s['lat'] is num && s['lng'] is num) {
            final latitude = (s['lat'] as num).toDouble();
            final longitude = (s['lng'] as num).toDouble();
            if (latitude >= -90 &&
                latitude <= 90 &&
                longitude >= -180 &&
                longitude <= 180) {
              stopsList.add(LatLng(latitude, longitude));
            }
        }
      }
    }

      try {
        final activeRoute = await ref
            .read(tripRepositoryProvider)
            .getActiveRoute(widget.tripId);
        final activePolyline =
            activeRoute?['polyline'] ?? activeRoute?['route_polyline'];
        if (activePolyline != null && activePolyline.toString().isNotEmpty) {
          polylineStr = activePolyline.toString();
        }
      } catch (error) {
        AppLogger.error('Failed to retrieve approved route geometry', error);
      }

      _routePoints = [];
      _routeUnavailable = true;
      if (polylineStr != null &&
          polylineStr.isNotEmpty &&
          _origin != null &&
          _destination != null) {
      try {
          final points = decodePolyline(polylineStr);
          if (points.length >= 2 &&
              _haversineKm(
                    _origin!.latitude,
                    _origin!.longitude,
                    points.first.latitude,
                    points.first.longitude,
                  ) <=
                  10 &&
              _haversineKm(
                    _destination!.latitude,
                    _destination!.longitude,
                    points.last.latitude,
                    points.last.longitude,
                  ) <=
                  10) {
            _routePoints = points;
            _routeUnavailable = false;
          }
        } on FormatException catch (error) {
          AppLogger.warning('Approved trip route could not be decoded: $error');
          _routeUnavailable = true;
        }
    }
    _stops = stopsList;
    } catch (error) {
      AppLogger.error('Failed to prepare trip navigation data', error);
      _routePoints = [];
      _routeUnavailable = true;
    } finally {
      _routeLoadInProgress = false;
      _hasLoadedRouteData = true;
    if (mounted) {
      setState(() => _recomputeLiveEtaAndMarkers());
    }
  }
  }

  @override
  void dispose() {
    _positionSubscription?.cancel();
    _connectivitySubscription?.cancel();
    _mapController?.dispose();
    super.dispose();
  }

  Future<void> _launchExternalGoogleMaps() async {
    if (!_canOpenExternalRoute) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text(
            'Valid origin and destination coordinates are required for this trip.',
          ),
          backgroundColor: AppColors.error,
        ),
      );
      return;
    }

    final origin = _tripInProgress && _currentPosition != null
        ? LatLng(_currentPosition!.latitude, _currentPosition!.longitude)
        : (_origin ??
              (_currentPosition != null
                  ? LatLng(
                      _currentPosition!.latitude,
                      _currentPosition!.longitude,
                    )
                  : null));
    final googleMapsUrl = Uri.https('www.google.com', '/maps/dir/', {
      'api': '1',
      if (origin != null) 'origin': '${origin.latitude},${origin.longitude}',
      'destination': '${_destination!.latitude},${_destination!.longitude}',
      'travelmode': 'driving',
    });
    if (await canLaunchUrl(googleMapsUrl)) {
      await launchUrl(googleMapsUrl, mode: LaunchMode.externalApplication);
    } else if (mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Could not launch external Google Maps navigation'),
        ),
      );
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
              Expanded(
                child: Text(
                  'Report Obstruction / Detour',
                  style: TextStyle(fontSize: 16),
                ),
              ),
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
                  decoration: const InputDecoration(
                    labelText: 'Reason Category',
                  ),
                  items: reasons
                      .map(
                        (r) => DropdownMenuItem(
                          value: r['value'],
                          child: Text(r['label']!),
                        ),
                      )
                      .toList(),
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
            TextButton(
              onPressed: isSubmitting ? null : () => Navigator.pop(dialogCtx),
              child: const Text('Cancel'),
            ),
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
                          ref.invalidate(
                            singleTripProvider(widget.tripId.toString()),
                          );
                          ScaffoldMessenger.of(context).showSnackBar(
                            const SnackBar(
                              backgroundColor: AppColors.success,
                              content: Text(
                                'Obstruction reported & dispatch notified.',
                              ),
                            ),
                          );
                        }
                      } catch (err) {
                        if (ctx.mounted) {
                          setDialogState(() => isSubmitting = false);
                        }
                        if (mounted) {
                          ScaffoldMessenger.of(context).showSnackBar(
                            SnackBar(
                              backgroundColor: AppColors.error,
                              content: Text('Failed: $err'),
                            ),
                          );
                        }
                      }
                    },
              child: isSubmitting
                  ? const SizedBox(
                      width: 16,
                      height: 16,
                      child: CircularProgressIndicator(
                        strokeWidth: 2,
                        color: Colors.white,
                      ),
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
        appBar: VahanAppHeader(
          title: 'Live Navigation — #${widget.tripId}',
          showBack: true,
        ),
        body: const LoadingState(message: 'Loading approved route...'),
      ),
      error: (err, _) => Scaffold(
        appBar: VahanAppHeader(
          title: 'Live Navigation — #${widget.tripId}',
          showBack: true,
        ),
        body: ErrorState(
          message: err.toString().replaceFirst('Exception: ', ''),
          onRetry: () =>
              ref.invalidate(singleTripProvider(widget.tripId.toString())),
        ),
      ),
      data: (trip) {
        WidgetsBinding.instance.addPostFrameCallback(
          (_) => _hydrateRouteData(trip),
        );

        final routeStatus = trip['route_status']?.toString() ?? 'APPROVED';
        final isDeviated =
            routeStatus == 'DEVIATION_SUSPECTED' ||
            routeStatus == 'DEVIATION_CONFIRMED';
        final mapTarget = _tripInProgress && _currentPosition != null
            ? LatLng(_currentPosition!.latitude, _currentPosition!.longitude)
            : (_origin ??
                  _destination ??
                  (_currentPosition != null
                      ? LatLng(
                          _currentPosition!.latitude,
                          _currentPosition!.longitude,
                        )
                      : null));

        return Scaffold(
          appBar: VahanAppHeader(
            title: 'Trip #${widget.tripId} Navigation',
            showBack: true,
            actions: [
              IconButton(
                icon: const Icon(Icons.directions_rounded),
                tooltip: 'Turn-by-Turn in Google Maps',
                onPressed: _canOpenExternalRoute
                    ? _launchExternalGoogleMaps
                    : null,
              ),
            ],
          ),
          body: Stack(
            children: [
              if (mapTarget != null && _mapsApiKeyConfigured)
                GoogleMap(
                  initialCameraPosition: CameraPosition(
                    target: mapTarget,
                    zoom: 11.5,
                  ),
                  markers: _markers,
                  polylines: _polylines,
                  myLocationEnabled: _currentPosition != null,
                  myLocationButtonEnabled: _currentPosition != null,
                  compassEnabled: true,
                  mapToolbarEnabled: false,
                  onMapCreated: (controller) {
                    _mapController = controller;
                    _updateMarkers();
                  },
                )
              else
                Positioned.fill(
                  child: Container(
                    color: Theme.of(context).scaffoldBackgroundColor,
                    padding: const EdgeInsets.all(24),
                    child: Center(
                      child: InformationCard(
                        borderColor: AppColors.error,
                        child: Column(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            const Icon(
                              Icons.map_outlined,
                              color: AppColors.error,
                              size: 36,
                            ),
                            const SizedBox(height: 12),
                            Text(
                              _mapsApiKeyConfigured
                                  ? 'Trip coordinates are unavailable'
                                  : 'Google Maps is not configured for this build',
                              textAlign: TextAlign.center,
                              style: const TextStyle(
                                fontWeight: FontWeight.w800,
                              ),
                            ),
                            const SizedBox(height: 8),
                            Text(
                              _mapsApiKeyConfigured
                                  ? 'Dispatch must provide valid origin and destination coordinates before navigation can start.'
                                  : 'Set MAPS_API_KEY in Android local.properties or the build environment, then retry.',
                              textAlign: TextAlign.center,
                              style: const TextStyle(
                                fontSize: 13,
                                color: AppColors.coolGray,
                              ),
                            ),
                            const SizedBox(height: 12),
                            if (!_mapsApiKeyConfigured)
                              OutlinedButton.icon(
                                onPressed: _checkMapsApiKey,
                                icon: const Icon(Icons.refresh),
                                label: const Text('Retry map setup'),
                              ),
                            if (_destination != null)
                              TextButton.icon(
                                onPressed: _launchExternalGoogleMaps,
                                icon: const Icon(Icons.open_in_new),
                                label: const Text(
                                  'Open this trip in Google Maps',
                                ),
                              ),
                          ],
                        ),
                      ),
                    ),
                  ),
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
                            Icon(
                              Icons.cloud_off,
                              color: AppColors.warning,
                              size: 18,
                            ),
                            SizedBox(width: 8),
                            Expanded(
                              child: Text(
                                'Offline Mode: Cached route shown. GPS points will sync later.',
                                style: TextStyle(
                                  fontSize: 12,
                                  fontWeight: FontWeight.w600,
                                ),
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
                            Icon(
                              Icons.warning_rounded,
                              color: AppColors.error,
                              size: 18,
                            ),
                            SizedBox(width: 8),
                            Expanded(
                              child: Text(
                                'Destination coordinates missing — contact dispatch before starting navigation.',
                                style: TextStyle(
                                  fontSize: 12,
                                  fontWeight: FontWeight.w600,
                                  color: AppColors.error,
                                ),
                              ),
                            ),
                          ],
                        ),
                      ),
                    if (_routeUnavailable && _destination != null)
                      const InformationCard(
                        margin: EdgeInsets.only(bottom: 8),
                        borderColor: AppColors.warning,
                        child: Row(
                          children: [
                            Icon(
                              Icons.route_outlined,
                              color: AppColors.warning,
                              size: 18,
                            ),
                            SizedBox(width: 8),
                            Expanded(
                              child: Text(
                                'No verified route geometry is available for this trip. Distances and ETA are withheld until dispatch provides an approved route.',
                                style: TextStyle(
                                  fontSize: 12,
                                  fontWeight: FontWeight.w600,
                                ),
                              ),
                            ),
                          ],
                        ),
                      ),
                    if (_gpsUnavailable &&
                        (_tripInProgress ||
                            _locationServiceDisabled ||
                            _locationPermission == LocationPermission.denied ||
                            _locationPermission ==
                                LocationPermission.deniedForever))
                      InformationCard(
                        margin: const EdgeInsets.only(bottom: 8),
                        borderColor: AppColors.warning,
                        child: Row(
                          children: [
                            const Icon(
                              Icons.gps_off_rounded,
                              color: AppColors.warning,
                              size: 18,
                            ),
                            const SizedBox(width: 8),
                            Expanded(
                              child: Text(
                                _locationServiceDisabled
                                    ? 'Device location services are disabled. Enable GPS to track live position and ETA.'
                                    : (_locationPermission ==
                                              LocationPermission.denied ||
                                          _locationPermission ==
                                              LocationPermission.deniedForever)
                                    ? 'Location permission is required for live GPS tracking and ETA.'
                                    : 'No fresh GPS fix is available. Check device location services and permissions. Live position and ETA are withheld.',
                                style: const TextStyle(
                                  fontSize: 12,
                                  fontWeight: FontWeight.w600,
                                ),
                              ),
                            ),
                            TextButton(
                              onPressed: _handleGpsAction,
                              child: Text(
                                _locationServiceDisabled
                                    ? 'Enable GPS'
                                    : _locationPermission ==
                                          LocationPermission.deniedForever
                                    ? 'Settings'
                                    : _locationPermission ==
                                          LocationPermission.denied
                                    ? 'Grant'
                                    : 'Retry',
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
                            const Icon(
                              Icons.warning_amber_rounded,
                              color: AppColors.error,
                            ),
                            const SizedBox(width: 8),
                            const Expanded(
                              child: Text(
                                'Off approved route corridor! Report detour if unavoidable.',
                                style: TextStyle(
                                  fontSize: 12.5,
                                  fontWeight: FontWeight.w700,
                                  color: AppColors.error,
                              ),
                            ),
                            ),
                            TextButton(
                              onPressed: _showObstructionReportDialog,
                              child: const Text('Report'),
                            ),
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
                              const Text(
                                'Remaining',
                                style: TextStyle(
                                  fontSize: 11.5,
                                  color: AppColors.coolGray,
                                ),
                              ),
                              Text(
                                _distanceLeft,
                                style: const TextStyle(
                                  fontWeight: FontWeight.w800,
                                  fontSize: 16,
                                ),
                              ),
                            ],
                          ),
                          StatusBadge.fromStatus(routeStatus, compact: true),
                          Column(
                            crossAxisAlignment: CrossAxisAlignment.end,
                            children: [
                              const Text(
                                'Live ETA',
                                style: TextStyle(
                                  fontSize: 11.5,
                                  color: AppColors.coolGray,
                                ),
                              ),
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
                              onPressed: _canOpenExternalRoute
                                  ? _launchExternalGoogleMaps
                                  : null,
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
