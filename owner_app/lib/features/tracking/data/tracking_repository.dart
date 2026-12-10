import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../core/network/api_client.dart';

final trackingRepositoryProvider = Provider<TrackingRepository>((ref) {
  final apiClient = ref.watch(apiClientProvider);
  return TrackingRepository(apiClient.dio);
});

enum GpsFreshness { live, lastKnown, stale, unavailable }

class LiveDriverLocation {
  final int driverId;
  final String driverName;
  final double? lat;
  final double? lng;
  final double? speedKmh;
  final double? heading;
  final int? batteryPercent;
  final String? dutyStatus;
  final int? vehicleId;
  final String? vehicleRegistration;
  final int? tripId;
  final DateTime? lastUpdated;
  final String? deviationStatus;

  const LiveDriverLocation({
    required this.driverId,
    required this.driverName,
    this.lat,
    this.lng,
    this.speedKmh,
    this.heading,
    this.batteryPercent,
    this.dutyStatus,
    this.vehicleId,
    this.vehicleRegistration,
    this.tripId,
    this.lastUpdated,
    this.deviationStatus,
  });

  bool get hasCoordinates =>
      lat != null &&
      lng != null &&
      !(lat!.abs() < 0.0001 && lng!.abs() < 0.0001);

  double get latitude => lat ?? 0.0;
  double get longitude => lng ?? 0.0;

  GpsFreshness get freshness {
    if (!hasCoordinates) return GpsFreshness.unavailable;
    if (lastUpdated == null) return GpsFreshness.lastKnown;
    final age = DateTime.now().toUtc().difference(lastUpdated!.toUtc());
    if (age <= const Duration(minutes: 2)) return GpsFreshness.live;
    if (age <= const Duration(minutes: 10)) return GpsFreshness.lastKnown;
    return GpsFreshness.stale;
  }

  String get freshnessLabel {
    switch (freshness) {
      case GpsFreshness.live:
        return 'LIVE';
      case GpsFreshness.lastKnown:
        return 'LAST_KNOWN';
      case GpsFreshness.stale:
        return 'STALE';
      case GpsFreshness.unavailable:
        return 'UNAVAILABLE';
    }
  }

  factory LiveDriverLocation.fromJson(Map<String, dynamic> json) {
    final rawLat = (json['latitude'] as num?)?.toDouble();
    final rawLng = (json['longitude'] as num?)?.toDouble();
    final rawSpeedKmh = (json['speed_kmh'] as num?)?.toDouble() ??
        (json['speed'] != null
            ? (json['speed'] as num).toDouble() * 3.6
            : null);

    return LiveDriverLocation(
      driverId: (json['driver_id'] as num?)?.toInt() ?? 0,
      driverName: (json['driver_name'] ?? 'Driver').toString(),
      lat: rawLat,
      lng: rawLng,
      speedKmh: rawSpeedKmh,
      heading: (json['heading'] as num?)?.toDouble(),
      batteryPercent: (json['battery_percent'] as num?)?.toInt(),
      dutyStatus: json['duty_status']?.toString(),
      vehicleId: (json['vehicle_id'] as num?)?.toInt(),
      vehicleRegistration: json['vehicle_registration']?.toString(),
      tripId: (json['trip_id'] as num?)?.toInt(),
      lastUpdated: DateTime.tryParse(
        (json['last_updated'] ?? json['received_at'] ?? json['timestamp'] ?? '')
            .toString(),
      ),
      deviationStatus: json['deviation_status']?.toString(),
    );
  }
}

class TrackingBreadcrumbPoint {
  final double lat;
  final double lng;
  final double? speed;
  final DateTime? timestamp;

  const TrackingBreadcrumbPoint({
    required this.lat,
    required this.lng,
    this.speed,
    this.timestamp,
  });

  factory TrackingBreadcrumbPoint.fromJson(Map<String, dynamic> json) {
    return TrackingBreadcrumbPoint(
      lat: (json['latitude'] ?? json['lat'] ?? 0.0).toDouble(),
      lng: (json['longitude'] ?? json['lng'] ?? 0.0).toDouble(),
      speed: (json['speed'] as num?)?.toDouble(),
      timestamp: DateTime.tryParse(json['timestamp']?.toString() ?? ''),
    );
  }
}

class TrackingRepository {
  final Dio _dio;

  TrackingRepository(this._dio);

  Future<List<LiveDriverLocation>> getFleetLiveLocations() async {
    try {
      final response = await _dio.get('/api/v1/tracking/fleet/live');
      final data = response.data is List ? response.data as List : const [];
      return data
          .whereType<Map>()
          .map((e) => LiveDriverLocation.fromJson(Map<String, dynamic>.from(e)))
          .toList();
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<Map<String, dynamic>> getDriverLocationHistory(
    int driverId, {
    int? tripId,
    String? startTime,
    String? endTime,
    int page = 1,
    int pageSize = 1000,
  }) async {
    try {
      final response = await _dio.get(
        '/api/v1/tracking/driver/$driverId/locations',
        queryParameters: {
          'page': page,
          'page_size': pageSize,
          if (tripId != null) 'trip_id': tripId,
          if (startTime != null) 'start_time': startTime,
          if (endTime != null) 'end_time': endTime,
        },
      );
      return Map<String, dynamic>.from(response.data as Map);
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<Map<String, dynamic>> getDriverTrackingAnalytics(int driverId) async {
    try {
      final response = await _dio.get('/api/v1/tracking/driver/$driverId/analytics');
      return Map<String, dynamic>.from(response.data as Map);
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<List<TrackingBreadcrumbPoint>> getTripRouteLocations(int tripId) async {
    try {
      final response = await _dio.get('/api/v1/tracking/trip/$tripId/route');
      final data = response.data is List ? response.data as List : const [];
      return data
          .whereType<Map>()
          .map((e) => TrackingBreadcrumbPoint.fromJson(Map<String, dynamic>.from(e)))
          .toList();
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }
}
