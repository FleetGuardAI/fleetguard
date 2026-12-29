import 'dart:async';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:google_maps_flutter/google_maps_flutter.dart';
import 'package:intl/intl.dart';
import '../../../../core/theme/app_colors.dart';
import '../../../../core/widgets/empty_state_widget.dart';
import '../../../../core/widgets/error_state_widget.dart';
import '../../../../core/widgets/vahan_components.dart';
import '../../data/tracking_repository.dart';
import '../providers/tracking_provider.dart';

class LiveTrackingScreen extends ConsumerStatefulWidget {
  final bool embedded;
  const LiveTrackingScreen({super.key, this.embedded = false});

  @override
  ConsumerState<LiveTrackingScreen> createState() => _LiveTrackingScreenState();
}

class _LiveTrackingScreenState extends ConsumerState<LiveTrackingScreen> {
  static const MethodChannel _mapsChannel = MethodChannel('com.fleetguard.owner/maps');
  static const String _envMapsApiKey = String.fromEnvironment('MAPS_API_KEY');

  GoogleMapController? _mapController;
  bool _isMapReady = false;
  bool _mapsApiKeyConfigured = _envMapsApiKey.trim().isNotEmpty;
  String? _mapLoadError;
  String _filter = 'ALL'; // ALL, LIVE, STALE, UNAVAILABLE
  int? _selectedDriverId;
  List<TrackingBreadcrumbPoint> _playbackPoints = const [];
  Map<String, dynamic>? _driverAnalytics;
  bool _loadingTrail = false;
  String? _trailError;

  @override
  void initState() {
    super.initState();
    if (!_mapsApiKeyConfigured) {
      _mapsApiKeyConfigured = defaultTargetPlatform != TargetPlatform.android;
      if (defaultTargetPlatform == TargetPlatform.android) {
        _checkMapsApiKey();
      }
    }
  }

  @override
  void dispose() {
    _mapController?.dispose();
    _mapController = null;
    super.dispose();
  }

  Future<void> _checkMapsApiKey() async {
    try {
      final configured =
          await _mapsChannel.invokeMethod<bool>('isApiKeyConfigured') ?? false;
      if (mounted) {
        setState(() {
          _mapsApiKeyConfigured = configured;
          _mapLoadError = configured
              ? null
              : 'Google Maps API key is missing in Android configuration.';
        });
      }
    } catch (_) {
      if (mounted && _envMapsApiKey.trim().isEmpty) {
        setState(() {
          _mapsApiKeyConfigured = false;
          _mapLoadError = 'Google Maps configuration channel unavailable.';
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final locationsAsync = ref.watch(fleetLocationsProvider);

    final body = locationsAsync.when(
        data: (locations) {
          final liveCount = locations
              .where((l) => l.freshness == GpsFreshness.live)
              .length;
          final staleCount = locations
              .where((l) => l.freshness == GpsFreshness.stale)
              .length;
          final offlineCount = locations
              .where((l) => l.freshness == GpsFreshness.unavailable)
              .length;

          final filteredList = locations.where((loc) {
            switch (_filter) {
              case 'LIVE':
                return loc.freshness == GpsFreshness.live;
              case 'STALE':
                return loc.freshness == GpsFreshness.stale;
              case 'UNAVAILABLE':
                return loc.freshness == GpsFreshness.unavailable;
              default:
                return true;
            }
          }).toList();

          final mappable =
              filteredList.where((loc) => loc.hasCoordinates).toList();
          final unavailable = locations
              .where((loc) => !loc.hasCoordinates)
              .toList();

          final markers = mappable.map((loc) {
            double hue;
            switch (loc.freshness) {
              case GpsFreshness.live:
                hue = BitmapDescriptor.hueGreen;
                break;
              case GpsFreshness.lastKnown:
                hue = BitmapDescriptor.hueOrange;
                break;
              case GpsFreshness.stale:
                hue = BitmapDescriptor.hueOrange;
                break;
              case GpsFreshness.unavailable:
                hue = BitmapDescriptor.hueRed;
                break;
            }
            return Marker(
              markerId: MarkerId('driver_${loc.driverId}'),
              position: LatLng(loc.latitude, loc.longitude),
              infoWindow: InfoWindow(
                title: loc.vehicleRegistration != null
                    ? '${loc.vehicleRegistration} • ${loc.driverName}'
                    : loc.driverName,
                snippet:
                    '${loc.freshnessLabel.replaceAll('_', ' ')}${loc.speedKmh != null ? ' • ${loc.speedKmh!.toStringAsFixed(0)} km/h' : ''}',
              ),
              icon: BitmapDescriptor.defaultMarkerWithHue(hue),
              onTap: () => _selectDriver(loc),
            );
          }).toSet();

          final polylines = <Polyline>{};
          if (_playbackPoints.length >= 2) {
            polylines.add(
              Polyline(
                polylineId: const PolylineId('driver_trail'),
                color: AppColors.primary,
                width: 4,
                points: _playbackPoints
                    .map((p) => LatLng(p.lat, p.lng))
                    .toList(),
              ),
            );
          }

          return Column(
            children: [
              // Telemetry Map Area (never uses fake New Delhi fallback)
              Expanded(
                flex: 3,
                child: (!_mapsApiKeyConfigured || _mapLoadError != null)
                    ? _buildMapConfigFallbackBanner(mappable)
                    : mappable.isEmpty
                        ? _buildNoGpsBanner(locations, unavailable)
                        : Stack(
                            children: [
                              GoogleMap(
                                initialCameraPosition: CameraPosition(
                                  target: LatLng(
                                    mappable.first.latitude,
                                    mappable.first.longitude,
                                  ),
                                  zoom: mappable.length == 1 ? 13 : 6,
                                ),
                                markers: markers,
                                polylines: polylines,
                                myLocationEnabled: false,
                                myLocationButtonEnabled: false,
                                mapToolbarEnabled: false,
                                zoomControlsEnabled: false,
                                onMapCreated: (controller) {
                                  _mapController = controller;
                                  if (mounted) {
                                    setState(() => _isMapReady = true);
                                  }
                                  _fitAllMarkers(mappable);
                                },
                              ),
                              Positioned(
                                top: 12,
                                left: 12,
                                right: 12,
                                child: VahanCard(
                                  padding: const EdgeInsets.symmetric(
                                      horizontal: 14, vertical: 10),
                                  child: Row(
                                    children: [
                                      Icon(
                                        Icons.satellite_alt_rounded,
                                        size: 18,
                                        color: liveCount > 0
                                            ? AppColors.statusGreen
                                            : AppColors.statusAmber,
                                      ),
                                      const SizedBox(width: 8),
                                      Expanded(
                                        child: Text(
                                          '$liveCount Live • $staleCount Stale • $offlineCount Offline',
                                          style: const TextStyle(
                                            fontWeight: FontWeight.w700,
                                            fontSize: 12,
                                          ),
                                        ),
                                      ),
                                    ],
                                  ),
                                ),
                              ),
                              if (_isMapReady && mappable.isNotEmpty)
                                Positioned(
                                  right: 12,
                                  bottom: 12,
                                  child: FloatingActionButton.small(
                                    heroTag: 'recenter_fleet',
                                    backgroundColor: AppColors.primary,
                                    foregroundColor: Colors.white,
                                    tooltip: 'Fit All Vehicles',
                                    onPressed: () => _fitAllMarkers(mappable),
                                    child: const Icon(Icons.center_focus_strong),
                                  ),
                                ),
                            ],
                          ),
              ),

              // Filter Chips + Telemetry List
              Container(
                padding:
                    const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
                decoration: BoxDecoration(
                  color: isDark
                      ? AppColors.darkCardBackground
                      : AppColors.lightCardBackground,
                  border: Border(
                    top: BorderSide(
                      color: isDark ? AppColors.darkBorder : AppColors.lightBorder,
                    ),
                  ),
                ),
                child: SingleChildScrollView(
                  scrollDirection: Axis.horizontal,
                  child: Row(
                    children: [
                      _filterChip('ALL', 'All (${locations.length})'),
                      const SizedBox(width: 8),
                      _filterChip('LIVE', 'Live ($liveCount)'),
                      const SizedBox(width: 8),
                      _filterChip('STALE', 'Stale ($staleCount)'),
                      const SizedBox(width: 8),
                      _filterChip(
                          'UNAVAILABLE', 'Offline ($offlineCount)'),
                    ],
                  ),
                ),
              ),
              Expanded(
                flex: 2,
                child: filteredList.isEmpty
                    ? const EmptyStateWidget(
                        icon: Icons.gps_off_rounded,
                        title: 'No Matching Telemetry',
                        message:
                            'No vehicles match the selected GPS freshness filter.',
                      )
                    : ListView.builder(
                        padding: const EdgeInsets.all(12),
                        itemCount: filteredList.length,
                        itemBuilder: (ctx, idx) {
                          final loc = filteredList[idx];
                          final isSelected = _selectedDriverId == loc.driverId;
                          return Padding(
                            padding: const EdgeInsets.only(bottom: 10),
                            child: VahanCard(
                              padding: const EdgeInsets.all(12),
                              borderColor:
                                  isSelected ? AppColors.primary : null,
                              onTap: () => _selectDriver(loc),
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Row(
                                    children: [
                                      Expanded(
                                        child: Text(
                                          loc.vehicleRegistration != null
                                              ? '${loc.vehicleRegistration} • ${loc.driverName}'
                                              : loc.driverName,
                                          style: const TextStyle(
                                            fontWeight: FontWeight.w700,
                                            fontSize: 14,
                                          ),
                                        ),
                                      ),
                                      VahanStatusBadge(
                                        label: loc.freshnessLabel
                                            .replaceAll('_', ' '),
                                        color: _freshnessColor(loc.freshness),
                                      ),
                                    ],
                                  ),
                                  const SizedBox(height: 6),
                                  Row(
                                    children: [
                                      Icon(
                                        Icons.speed_rounded,
                                        size: 14,
                                        color: Colors.grey.shade600,
                                      ),
                                      const SizedBox(width: 4),
                                      Text(
                                        loc.speedKmh != null
                                            ? '${loc.speedKmh!.toStringAsFixed(0)} km/h'
                                            : 'Speed N/A',
                                        style: const TextStyle(fontSize: 12),
                                      ),
                                      const SizedBox(width: 12),
                                      if (loc.batteryPercent != null) ...[
                                        Icon(
                                          Icons.battery_std_rounded,
                                          size: 14,
                                          color: Colors.grey.shade600,
                                        ),
                                        Text(
                                          '${loc.batteryPercent}%',
                                          style: const TextStyle(fontSize: 12),
                                        ),
                                        const SizedBox(width: 12),
                                      ],
                                      Expanded(
                                        child: Text(
                                          loc.lastUpdated != null
                                              ? 'Updated ${DateFormat('MMM d, HH:mm').format(loc.lastUpdated!.toLocal())}'
                                              : 'No timestamp reported',
                                          textAlign: TextAlign.right,
                                          style: TextStyle(
                                            fontSize: 11,
                                            color: Colors.grey.shade600,
                                          ),
                                        ),
                                      ),
                                    ],
                                  ),
                                  if (isSelected) ...[
                                    const Divider(height: 16),
                                    Row(
                                      children: [
                                        OutlinedButton.icon(
                                          onPressed: _loadingTrail
                                              ? null
                                              : () => _loadDriverTrail(loc),
                                          icon: _loadingTrail
                                              ? const SizedBox(
                                                  width: 14,
                                                  height: 14,
                                                  child:
                                                      CircularProgressIndicator(
                                                          strokeWidth: 2),
                                                )
                                              : const Icon(Icons.timeline,
                                                  size: 16),
                                          label: Text(loc.tripId != null
                                              ? 'Load Trip Trail'
                                              : 'Load 24h Trail'),
                                        ),
                                        if (_driverAnalytics != null) ...[
                                          const SizedBox(width: 12),
                                          Expanded(
                                            child: Text(
                                              'Pts: ${_playbackPoints.length} • Dist: ${((_driverAnalytics!['total_distance_km'] ?? 0) as num).toStringAsFixed(1)} km',
                                              style: const TextStyle(
                                                fontSize: 12,
                                                fontWeight: FontWeight.w600,
                                              ),
                                            ),
                                          ),
                                        ],
                                      ],
                                    ),
                                    if (_trailError != null)
                                      Padding(
                                        padding: const EdgeInsets.only(top: 6),
                                        child: Text(
                                          _trailError!,
                                          style: const TextStyle(
                                            color: AppColors.statusRed,
                                            fontSize: 12,
                                          ),
                                        ),
                                      ),
                                  ],
                                ],
                              ),
                            ),
                          );
                        },
                      ),
              ),
            ],
          );
        },
        loading: () => const Center(
          child: CircularProgressIndicator(color: AppColors.primary),
        ),
        error: (err, _) => ErrorStateWidget(
          message: 'Could not load live telemetry: $err',
          onRetry: () => ref.invalidate(fleetLocationsProvider),
        ),
      );

    if (widget.embedded) {
      return Container(
        color: isDark ? AppColors.darkBackground : AppColors.lightBackground,
        child: body,
      );
    }

    return Scaffold(
      backgroundColor:
          isDark ? AppColors.darkBackground : AppColors.lightBackground,
      appBar: AppBar(
        title: const Text('Live Fleet Tracking'),
        actions: [
          if (_playbackPoints.isNotEmpty)
            TextButton.icon(
              onPressed: () {
                setState(() {
                  _playbackPoints = const [];
                  _driverAnalytics = null;
                  _trailError = null;
                });
              },
              icon: const Icon(Icons.layers_clear_rounded, size: 18),
              label: const Text('Clear Trail'),
            ),
          IconButton(
            icon: const Icon(Icons.refresh_rounded),
            tooltip: 'Refresh GPS Feed',
            onPressed: () => ref.invalidate(fleetLocationsProvider),
          ),
        ],
      ),
      body: body,
    );
  }

  Widget _buildMapConfigFallbackBanner(List<LiveDriverLocation> mappable) {
    return Container(
      width: double.infinity,
      margin: const EdgeInsets.all(16),
      padding: const EdgeInsets.all(20),
      decoration: BoxDecoration(
        color: AppColors.statusAmber.withValues(alpha: 0.08),
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: AppColors.statusAmber.withValues(alpha: 0.35)),
      ),
      child: Column(
        mainAxisAlignment: MainAxisAlignment.center,
        children: [
          const Icon(Icons.map_outlined, size: 44, color: AppColors.statusAmber),
          const SizedBox(height: 10),
          const Text(
            'Interactive Map Unavailable',
            style: TextStyle(fontSize: 16, fontWeight: FontWeight.bold),
            textAlign: TextAlign.center,
          ),
          const SizedBox(height: 6),
          Text(
            _mapLoadError ??
                'Google Maps API key is not configured (set MAPS_API_KEY). Live coordinates remain visible below.',
            textAlign: TextAlign.center,
            style: const TextStyle(fontSize: 12, color: Colors.grey),
          ),
          const SizedBox(height: 10),
          if (mappable.isNotEmpty)
            Text(
              '${mappable.length} unit(s) reporting coordinates below',
              style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w600),
            ),
          const SizedBox(height: 10),
          OutlinedButton.icon(
            onPressed: _checkMapsApiKey,
            icon: const Icon(Icons.refresh),
            label: const Text('Retry Map Setup'),
          ),
        ],
      ),
    );
  }

  Widget _buildNoGpsBanner(
    List<LiveDriverLocation> all,
    List<LiveDriverLocation> unavailable,
  ) {
    return Container(
      width: double.infinity,
      margin: const EdgeInsets.all(16),
      padding: const EdgeInsets.all(20),
      decoration: BoxDecoration(
        color: AppColors.statusAmber.withValues(alpha: 0.08),
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: AppColors.statusAmber.withValues(alpha: 0.3)),
      ),
      child: Column(
        mainAxisAlignment: MainAxisAlignment.center,
        children: [
          const Icon(Icons.gps_off_rounded,
              size: 48, color: AppColors.statusAmber),
          const SizedBox(height: 12),
          const Text(
            'No Live GPS Coordinates Available',
            style: TextStyle(fontSize: 16, fontWeight: FontWeight.bold),
            textAlign: TextAlign.center,
          ),
          const SizedBox(height: 6),
          Text(
            all.isEmpty
                ? 'No drivers or telematics devices have transmitted a GPS fix yet.'
                : '${unavailable.length} active unit(s) currently report GPS UNAVAILABLE.',
            textAlign: TextAlign.center,
            style: const TextStyle(fontSize: 13, color: Colors.grey),
          ),
          const SizedBox(height: 12),
          OutlinedButton.icon(
            onPressed: () => ref.invalidate(fleetLocationsProvider),
            icon: const Icon(Icons.refresh),
            label: const Text('Retry Telemetry'),
          ),
        ],
      ),
    );
  }

  Widget _filterChip(String value, String label) {
    final selected = _filter == value;
    return ChoiceChip(
      label: Text(label),
      selected: selected,
      onSelected: (_) => setState(() => _filter = value),
      selectedColor: AppColors.primary.withValues(alpha: 0.16),
    );
  }

  Color _freshnessColor(GpsFreshness f) {
    switch (f) {
      case GpsFreshness.live:
        return AppColors.statusGreen;
      case GpsFreshness.lastKnown:
        return AppColors.statusBlue;
      case GpsFreshness.stale:
        return AppColors.statusAmber;
      case GpsFreshness.unavailable:
        return AppColors.statusRed;
    }
  }

  Future<void> _selectDriver(LiveDriverLocation loc) async {
    setState(() {
      _selectedDriverId = loc.driverId;
      _trailError = null;
    });
    final ctrl = _mapController;
    if (loc.hasCoordinates && ctrl != null && mounted) {
      await ctrl.animateCamera(
        CameraUpdate.newLatLngZoom(LatLng(loc.latitude, loc.longitude), 14),
      );
    }
  }

  Future<void> _loadDriverTrail(LiveDriverLocation loc) async {
    setState(() {
      _loadingTrail = true;
      _trailError = null;
    });
    try {
      final repo = ref.read(trackingRepositoryProvider);
      List<TrackingBreadcrumbPoint> pts;
      if (loc.tripId != null) {
        pts = await repo.getTripRouteLocations(loc.tripId!);
      } else {
        final history = await repo.getDriverLocationHistory(
          loc.driverId,
          startTime: DateTime.now()
              .toUtc()
              .subtract(const Duration(hours: 24))
              .toIso8601String(),
          pageSize: 500,
        );
        final rawPts = history['points'] is List
            ? history['points'] as List
            : history['items'] is List
                ? history['items'] as List
                : const [];
        pts = rawPts
            .whereType<Map>()
            .map((e) => TrackingBreadcrumbPoint.tryFromJson(
                Map<String, dynamic>.from(e)))
            .whereType<TrackingBreadcrumbPoint>()
            .toList();
      }
      Map<String, dynamic>? analytics;
      try {
        analytics = await repo.getDriverTrackingAnalytics(loc.driverId);
      } catch (_) {}

      if (!mounted) return;
      setState(() {
        _playbackPoints = pts;
        _driverAnalytics = analytics;
        _loadingTrail = false;
        if (pts.isEmpty) {
          _trailError = 'No breadcrumb trail points found for this period.';
        }
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _loadingTrail = false;
        _trailError = e.toString().replaceFirst('Exception: ', '');
      });
    }
  }

  Future<void> _fitAllMarkers(List<LiveDriverLocation> locations) async {
    final valid = locations.where((l) => l.hasCoordinates).toList();
    final controller = _mapController;
    if (valid.isEmpty || controller == null || !mounted) return;

    if (valid.length == 1) {
      await controller.animateCamera(
        CameraUpdate.newLatLngZoom(
          LatLng(valid.first.latitude, valid.first.longitude),
          13,
        ),
      );
      return;
    }

    double minLat = valid.first.latitude;
    double minLong = valid.first.longitude;
    double maxLat = valid.first.latitude;
    double maxLong = valid.first.longitude;

    for (final loc in valid) {
      if (loc.latitude < minLat) minLat = loc.latitude;
      if (loc.longitude < minLong) minLong = loc.longitude;
      if (loc.latitude > maxLat) maxLat = loc.latitude;
      if (loc.longitude > maxLong) maxLong = loc.longitude;
    }

    if ((maxLat - minLat).abs() < 0.0005 &&
        (maxLong - minLong).abs() < 0.0005) {
      await controller.animateCamera(
        CameraUpdate.newLatLngZoom(LatLng(minLat, minLong), 13),
      );
      return;
    }

    await controller.animateCamera(
      CameraUpdate.newLatLngBounds(
        LatLngBounds(
          southwest: LatLng(minLat, minLong),
          northeast: LatLng(maxLat, maxLong),
        ),
        56.0,
      ),
    );
  }
}
