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
  final String? tripId;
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
      lat!.isFinite &&
      lng!.isFinite &&
      lat! >= -90.0 &&
      lat! <= 90.0 &&
      lng! >= -180.0 &&
      lng! <= 180.0 &&
      !(lat!.abs() < 0.0001 && lng!.abs() < 0.0001);

  double get latitude => lat ?? 0.0;
  double get longitude => lng ?? 0.0;

  bool isFutureTimestamp([DateTime? nowUtc]) {
    if (lastUpdated == null) return false;
    final ref = (nowUtc ?? DateTime.now().toUtc());
    return lastUpdated!.toUtc().isAfter(ref.add(const Duration(minutes: 2)));
  }

  GpsFreshness freshnessAt([DateTime? nowUtc]) {
    if (!hasCoordinates) return GpsFreshness.unavailable;
    if (lastUpdated == null) return GpsFreshness.unavailable;
    final ref = nowUtc ?? DateTime.now().toUtc();
    if (isFutureTimestamp(ref)) return GpsFreshness.unavailable;
    final age = ref.difference(lastUpdated!.toUtc());
    if (age <= const Duration(minutes: 15)) return GpsFreshness.live;
    if (age <= const Duration(hours: 24)) return GpsFreshness.stale;
    return GpsFreshness.unavailable;
  }

  GpsFreshness get freshness => freshnessAt();

  String get freshnessLabel {
    switch (freshness) {
      case GpsFreshness.live:
        return 'LIVE';
      case GpsFreshness.lastKnown:
        return 'STALE';
      case GpsFreshness.stale:
        return 'STALE';
      case GpsFreshness.unavailable:
        return 'OFFLINE';
    }
  }

  /// Merge an incoming WS update onto an existing record while preserving metadata
  /// omitted from delta messages (e.g. vehicleId, vehicleRegistration, dutyStatus).
  LiveDriverLocation mergeWith(LiveDriverLocation incoming) {
    final nowUtc = DateTime.now().toUtc();
    if (incoming.isFutureTimestamp(nowUtc)) {
      return this;
    }
    if (lastUpdated != null &&
        incoming.lastUpdated != null &&
        incoming.lastUpdated!.toUtc().isBefore(lastUpdated!.toUtc())) {
      return this;
    }
    if (lastUpdated != null && incoming.lastUpdated == null) {
      return this;
    }
    return LiveDriverLocation(
      driverId: incoming.driverId > 0 ? incoming.driverId : driverId,
      driverName: incoming.driverName.isNotEmpty ? incoming.driverName : driverName,
      lat: incoming.hasCoordinates ? incoming.lat : lat,
      lng: incoming.hasCoordinates ? incoming.lng : lng,
      speedKmh: incoming.speedKmh ?? speedKmh,
      heading: incoming.heading ?? heading,
      batteryPercent: incoming.batteryPercent ?? batteryPercent,
      dutyStatus: incoming.dutyStatus ?? dutyStatus,
      vehicleId: incoming.vehicleId ?? vehicleId,
      vehicleRegistration: incoming.vehicleRegistration ?? vehicleRegistration,
      tripId: incoming.tripId ?? tripId,
      lastUpdated: incoming.lastUpdated ?? lastUpdated,
      deviationStatus: incoming.deviationStatus ?? deviationStatus,
    );
  }

  factory LiveDriverLocation.fromJson(Map<String, dynamic> json) {
    final rawLat = (json['latitude'] as num?)?.toDouble();
    final rawLng = (json['longitude'] as num?)?.toDouble();
    final validCoords = rawLat != null &&
        rawLng != null &&
        rawLat.isFinite &&
        rawLng.isFinite &&
        rawLat >= -90.0 &&
        rawLat <= 90.0 &&
        rawLng >= -180.0 &&
        rawLng <= 180.0 &&
        !(rawLat.abs() < 0.0001 && rawLng.abs() < 0.0001);
    final rawSpeedKmh = (json['speed_kmh'] as num?)?.toDouble() ??
        (json['speed'] != null
            ? (json['speed'] as num).toDouble() * 3.6
            : null);

    final parsedTs = DateTime.tryParse(
      (json['last_updated'] ?? json['received_at'] ?? json['timestamp'] ?? '')
          .toString(),
    );
    final validTs = parsedTs != null &&
            !parsedTs.toUtc().isAfter(
                DateTime.now().toUtc().add(const Duration(minutes: 2)))
        ? parsedTs
        : null;

    return LiveDriverLocation(
      driverId: (json['driver_id'] as num?)?.toInt() ?? 0,
      driverName: (json['driver_name'] ?? 'Driver').toString(),
      lat: validCoords ? rawLat : null,
      lng: validCoords ? rawLng : null,
      speedKmh: rawSpeedKmh,
      heading: (json['heading'] as num?)?.toDouble(),
      batteryPercent: (json['battery_percent'] as num?)?.toInt(),
      dutyStatus: json['duty_status']?.toString(),
      vehicleId: (json['vehicle_id'] as num?)?.toInt(),
      vehicleRegistration: json['vehicle_registration']?.toString(),
      tripId: json['trip_id']?.toString(),
      lastUpdated: validTs,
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

  static TrackingBreadcrumbPoint? tryFromJson(Map<String, dynamic> json) {
    final rawLat = (json['latitude'] ?? json['lat']) as num?;
    final rawLng = (json['longitude'] ?? json['lng']) as num?;
    if (rawLat == null || rawLng == null) return null;
    final la = rawLat.toDouble();
    final lo = rawLng.toDouble();
    if (!la.isFinite ||
        !lo.isFinite ||
        la < -90.0 ||
        la > 90.0 ||
        lo < -180.0 ||
        lo > 180.0 ||
        (la.abs() < 0.0001 && lo.abs() < 0.0001)) {
      return null;
    }
    return TrackingBreadcrumbPoint(
      lat: la,
      lng: lo,
      speed: (json['speed'] as num?)?.toDouble(),
      timestamp: DateTime.tryParse(json['timestamp']?.toString() ?? ''),
    );
  }

  factory TrackingBreadcrumbPoint.fromJson(Map<String, dynamic> json) {
    final parsed = tryFromJson(json);
    if (parsed == null) {
      throw const FormatException('TrackingBreadcrumbPoint missing valid coordinates');
    }
    return parsed;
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

  Future<List<TrackingBreadcrumbPoint>> getTripRouteLocations(String tripId) async {
    try {
      final response = await _dio.get('/api/v1/tracking/trip/$tripId/route');
      final data = response.data is List ? response.data as List : const [];
      return data
          .whereType<Map>()
          .map((e) => TrackingBreadcrumbPoint.tryFromJson(
              Map<String, dynamic>.from(e)))
          .whereType<TrackingBreadcrumbPoint>()
          .toList();
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }
}
