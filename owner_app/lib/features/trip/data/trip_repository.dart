import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../core/network/api_client.dart';
import '../../../core/storage/offline_cache_service.dart';
import '../../../core/storage/secure_storage.dart';

final ownerTripRepositoryProvider = Provider<OwnerTripRepository>((ref) {
  final apiClient = ref.watch(apiClientProvider);
  final cache = ref.watch(offlineCacheServiceProvider);
  return OwnerTripRepository(apiClient.dio, cache);
});

class OwnerTrip {
  final int id;
  final String tripId;
  final String? lrNumber;
  final String status;
  final String? originLocation;
  final String? destinationLocation;
  final double? originLat;
  final double? originLng;
  final double? destinationLat;
  final double? destinationLng;
  final int? driverId;
  final int? vehicleId;
  final Map<String, dynamic>? driver;
  final Map<String, dynamic>? vehicle;
  final String? plannedStartTime;
  final String? plannedEndTime;
  final String? actualStartTime;
  final String? actualEndTime;
  final double? revenue;
  final double? plannedCost;
  final double? plannedFuelLiters;
  final double? cargoWeight;
  final String? cargoCategory;
  final String? customerName;
  final String? instructions;
  final double? plannedDistance;
  final double? actualDistance;
  final String? routePolyline;
  final String? routeStatus;
  final double? routeDistanceKm;
  final double? routeDurationHours;
  final double? routeTollEstimate;
  final int? approvedRouteVersionId;

  const OwnerTrip({
    required this.id,
    required this.tripId,
    this.lrNumber,
    required this.status,
    this.originLocation,
    this.destinationLocation,
    this.originLat,
    this.originLng,
    this.destinationLat,
    this.destinationLng,
    this.driverId,
    this.vehicleId,
    this.driver,
    this.vehicle,
    this.plannedStartTime,
    this.plannedEndTime,
    this.actualStartTime,
    this.actualEndTime,
    this.revenue,
    this.plannedCost,
    this.plannedFuelLiters,
    this.cargoWeight,
    this.cargoCategory,
    this.customerName,
    this.instructions,
    this.plannedDistance,
    this.actualDistance,
    this.routePolyline,
    this.routeStatus,
    this.routeDistanceKm,
    this.routeDurationHours,
    this.routeTollEstimate,
    this.approvedRouteVersionId,
  });

  factory OwnerTrip.fromJson(Map<String, dynamic> json) {
    return OwnerTrip(
      id: (json['id'] as num?)?.toInt() ?? 0,
      tripId: (json['trip_id'] ?? '').toString(),
      lrNumber: json['lr_number']?.toString(),
      status: (json['status'] ?? 'CREATED').toString(),
      originLocation: json['origin_location']?.toString(),
      destinationLocation: json['destination_location']?.toString(),
      originLat: (json['origin_lat'] as num?)?.toDouble(),
      originLng: (json['origin_lng'] as num?)?.toDouble(),
      destinationLat: (json['destination_lat'] as num?)?.toDouble(),
      destinationLng: (json['destination_lng'] as num?)?.toDouble(),
      driverId: (json['driver_id'] as num?)?.toInt(),
      vehicleId: (json['vehicle_id'] as num?)?.toInt(),
      driver: json['driver'] is Map
          ? Map<String, dynamic>.from(json['driver'] as Map)
          : null,
      vehicle: json['vehicle'] is Map
          ? Map<String, dynamic>.from(json['vehicle'] as Map)
          : null,
      plannedStartTime: json['planned_start_time']?.toString(),
      plannedEndTime: json['planned_end_time']?.toString(),
      actualStartTime: json['actual_start_time']?.toString(),
      actualEndTime: json['actual_end_time']?.toString(),
      revenue: (json['revenue'] as num?)?.toDouble(),
      plannedCost: (json['planned_cost'] as num?)?.toDouble(),
      plannedFuelLiters: (json['planned_fuel_liters'] as num?)?.toDouble(),
      cargoWeight: (json['cargo_weight'] as num?)?.toDouble(),
      cargoCategory: json['cargo_category']?.toString(),
      customerName: json['customer_name']?.toString(),
      instructions: json['instructions']?.toString(),
      plannedDistance: (json['planned_distance'] as num?)?.toDouble(),
      actualDistance: (json['actual_distance'] as num?)?.toDouble(),
      routePolyline: json['route_polyline']?.toString(),
      routeStatus: json['route_status']?.toString(),
      routeDistanceKm: (json['route_distance_km'] as num?)?.toDouble(),
      routeDurationHours: (json['route_duration_hours'] as num?)?.toDouble(),
      routeTollEstimate: (json['route_toll_estimate'] as num?)?.toDouble(),
      approvedRouteVersionId: (json['approved_route_version_id'] as num?)?.toInt(),
    );
  }
}

class OwnerTripRepository {
  final Dio _dio;
  final OfflineCacheService _cache;

  OwnerTripRepository(this._dio, this._cache);

  Future<List<OwnerTrip>> getFleetTrips({String? search, String? status}) async {
    final companyId = await SecureStorage.getCompanyId();
    try {
      final queryParameters = <String, dynamic>{'limit': 100};
      if (search != null && search.trim().isNotEmpty) {
        queryParameters['search'] = search.trim();
      }
      if (status != null && status != 'ALL') {
        queryParameters['status'] = status;
      }

      final response = await _dio.get(
        '/api/v1/owner/dashboard/trips',
        queryParameters: queryParameters,
      );
      final data = response.data is List ? response.data as List : const [];
      if ((search == null || search.isEmpty) &&
          (status == null || status == 'ALL')) {
        await _cache.writeJson('fleet_trips', data, companyId: companyId);
      }
      return data
          .whereType<Map>()
          .map((e) => OwnerTrip.fromJson(Map<String, dynamic>.from(e)))
          .toList();
    } catch (e) {
      final apiErr = ApiException.fromDio(e);
      if (apiErr.isNetworkError) {
        final cached =
            await _cache.readJson('fleet_trips', companyId: companyId);
        if (cached != null && cached.data is List) {
          return (cached.data as List)
              .whereType<Map>()
              .map((e) => OwnerTrip.fromJson(Map<String, dynamic>.from(e)))
              .toList();
        }
      }
      throw apiErr;
    }
  }

  Future<OwnerTrip> getTripDetail(int tripId) async {
    try {
      final response = await _dio.get('/api/v1/trips/$tripId');
      return OwnerTrip.fromJson(Map<String, dynamic>.from(response.data as Map));
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<OwnerTrip> createTrip(Map<String, dynamic> payload) async {
    try {
      final response = await _dio.post('/api/v1/trips', data: payload);
      return OwnerTrip.fromJson(Map<String, dynamic>.from(response.data as Map));
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<OwnerTrip> patchTrip(int tripId, Map<String, dynamic> payload) async {
    try {
      final response = await _dio.patch('/api/v1/trips/$tripId', data: payload);
      return OwnerTrip.fromJson(Map<String, dynamic>.from(response.data as Map));
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<OwnerTrip> updateTripStatus(int tripId, String status) =>
      patchTrip(tripId, {'status': status});

  Future<OwnerTrip> cancelTrip(int tripId, {String? reason}) async {
    try {
      final response = await _dio.post(
        '/api/v1/trips/$tripId/cancel',
        data: reason != null ? {'reason': reason} : null,
      );
      return OwnerTrip.fromJson(Map<String, dynamic>.from(response.data as Map));
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<Map<String, dynamic>> getTripVerification(int tripId) async {
    try {
      final response = await _dio.get('/api/v1/trips/$tripId/verification');
      return Map<String, dynamic>.from(response.data as Map);
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<Map<String, dynamic>?> getTripPod(int tripId) async {
    try {
      final verification = await getTripVerification(tripId);
      if (verification['pod'] is Map) {
        return Map<String, dynamic>.from(verification['pod'] as Map);
      }
      final fallback =
          await _dio.get('/api/v1/owner/dashboard/trips/$tripId/pod');
      return fallback.data is Map
          ? Map<String, dynamic>.from(fallback.data as Map)
          : null;
    } catch (_) {
      return null;
    }
  }

  Future<Map<String, dynamic>> getTripSettlement(int tripId) async {
    try {
      final response = await _dio.get('/api/v1/trips/$tripId/settlement');
      return Map<String, dynamic>.from(response.data as Map);
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<Map<String, dynamic>> getTripDocuments(int tripId) async {
    try {
      final response = await _dio.get('/api/v1/trips/$tripId/documents');
      return Map<String, dynamic>.from(response.data as Map);
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<Map<String, dynamic>> getDocumentDetail(String documentId) async {
    try {
      final response = await _dio.get('/api/v1/documents/$documentId');
      return Map<String, dynamic>.from(response.data as Map);
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<Map<String, dynamic>> generateTripDocument(
    int tripId, {
    required String templateType,
    bool forceRegenerate = false,
    String? paymentTerms,
  }) async {
    try {
      final response = await _dio.post(
        '/api/v1/trips/$tripId/documents/generate',
        data: {
          'template_type': templateType,
          'force_regenerate': forceRegenerate,
          if (paymentTerms != null) 'payment_terms': paymentTerms,
        },
      );
      return Map<String, dynamic>.from(response.data as Map);
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<Map<String, dynamic>> generateTrackingLink(
    int tripId, {
    int expiresHours = 48,
  }) async {
    try {
      final response = await _dio.post(
        '/api/v1/trips/$tripId/tracking-link',
        queryParameters: {'expires_in_hours': expiresHours},
      );
      return Map<String, dynamic>.from(response.data as Map);
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<List<Map<String, dynamic>>> autocompleteLocation(String query) async {
    if (query.trim().length < 2) return [];
    try {
      final res = await _dio.get(
        '/api/v1/locations/autocomplete',
        queryParameters: {'query': query.trim()},
      );
      return res.data is List
          ? (res.data as List)
              .whereType<Map>()
              .map((e) => Map<String, dynamic>.from(e))
              .toList()
          : [];
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<Map<String, dynamic>?> getLocationDetails(String placeId) async {
    try {
      final res = await _dio.get(
        '/api/v1/locations/details',
        queryParameters: {'place_id': placeId},
      );
      if (res.data is! Map) return null;
      final details = Map<String, dynamic>.from(res.data as Map);
      final lat = (details['lat'] as num?)?.toDouble();
      final lng = (details['lng'] as num?)?.toDouble();
      if (lat == null ||
          lng == null ||
          !lat.isFinite ||
          !lng.isFinite ||
          lat < -90 ||
          lat > 90 ||
          lng < -180 ||
          lng > 180 ||
          (lat.abs() < 1e-6 && lng.abs() < 1e-6)) {
        throw const FormatException('Selected place is missing valid coordinates.');
      }
      return details;
    } catch (e) {
      if (e is FormatException) {
        throw ApiException(message: e.message);
      }
      throw ApiException.fromDio(e);
    }
  }

  Future<Map<String, dynamic>> calculateRoutes(int tripId) async {
    try {
      final response = await _dio.post('/api/v1/trips/$tripId/routes/calculate');
      return Map<String, dynamic>.from(response.data as Map);
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<Map<String, dynamic>> approveRoute(
    int tripId, {
    required String routeId,
    Map<String, dynamic>? routeData,
    String? reason,
  }) async {
    try {
      final response = await _dio.post(
        '/api/v1/trips/$tripId/routes/approve',
        data: {
          'route_option_id': routeId,
          if (routeData != null) 'route_data': routeData,
          if (reason != null && reason.isNotEmpty) 'selection_reason': reason,
        },
      );
      return Map<String, dynamic>.from(response.data as Map);
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<Map<String, dynamic>> getActiveRoute(int tripId) async {
    try {
      final response = await _dio.get('/api/v1/trips/$tripId/routes/active');
      return Map<String, dynamic>.from(response.data as Map);
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<List<dynamic>> getRouteVersions(int tripId) async {
    try {
      final response = await _dio.get('/api/v1/trips/$tripId/routes/versions');
      return response.data is List ? response.data as List<dynamic> : const [];
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<Map<String, dynamic>> recalculateRoute(
    int tripId, {
    required double currentLat,
    required double currentLng,
    String? reason,
  }) async {
    try {
      final response = await _dio.post(
        '/api/v1/trips/$tripId/routes/recalculate',
        data: {
          'current_lat': currentLat,
          'current_lng': currentLng,
          if (reason != null) 'reason': reason,
        },
      );
      return Map<String, dynamic>.from(response.data as Map);
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<List<dynamic>> getDeviations(int tripId) async {
    try {
      final response = await _dio.get('/api/v1/trips/$tripId/deviations');
      return response.data is List ? response.data as List<dynamic> : const [];
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<Map<String, dynamic>> acknowledgeDeviation(
    int tripId,
    String eventId,
  ) async {
    try {
      final response = await _dio.post(
        '/api/v1/trips/$tripId/deviations/$eventId/acknowledge',
      );
      return Map<String, dynamic>.from(response.data as Map);
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<Map<String, dynamic>> resolveDeviation(
    int tripId,
    String eventId, {
    required String managerNotes,
    String resolutionStatus = 'RESOLVED',
  }) async {
    try {
      final response = await _dio.post(
        '/api/v1/trips/$tripId/deviations/$eventId/resolve',
        data: {
          'manager_notes': managerNotes,
          'resolution_status': resolutionStatus,
        },
      );
      return Map<String, dynamic>.from(response.data as Map);
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<List<dynamic>> getDriverLocations(int driverId) async {
    try {
      final response =
          await _dio.get('/api/v1/tracking/driver/$driverId/locations');
      if (response.data is Map && response.data['points'] is List) {
        return response.data['points'] as List<dynamic>;
      }
      if (response.data is List) return response.data as List<dynamic>;
      return const [];
    } catch (_) {
      return const [];
    }
  }
}
