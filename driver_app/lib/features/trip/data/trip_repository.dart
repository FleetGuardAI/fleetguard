import 'dart:io';
import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../../core/network/api_client.dart';
import '../../../../core/network/api_endpoints.dart';

final tripRepositoryProvider = Provider<TripRepository>((ref) {
  final apiClient = ref.watch(apiClientProvider);
  return TripRepository(apiClient.dio);
});

class TripRepository {
  TripRepository(this._dio);
  final Dio _dio;

  Future<List<dynamic>> getTodayTrips() async {
    try {
      final response = await _dio.get(ApiEndpoints.todayTrips);
      return response.data is List ? response.data as List : [];
    } catch (e) {
      throw Exception('Failed to get today trips: $e');
    }
  }

  Future<List<dynamic>> getTripHistory({int limit = 50}) async {
    try {
      final response = await _dio.get(
        ApiEndpoints.tripHistory,
        queryParameters: {'limit': limit},
      );
      return response.data is List ? response.data as List : [];
    } catch (e) {
      throw Exception('Failed to get trip history: $e');
    }
  }

  Future<Map<String, dynamic>> acceptTrip(int tripId) async {
    try {
      final response = await _dio.post(ApiEndpoints.tripAccept(tripId));
      return Map<String, dynamic>.from(response.data as Map);
    } catch (e) {
      throw Exception('Failed to accept trip: $e');
    }
  }

  Future<Map<String, dynamic>> uploadTripStartSelfie(int tripId, File file) async {
    try {
      final formData = FormData.fromMap({
        'file': await MultipartFile.fromFile(file.path),
      });
      final response = await _dio.post(
        ApiEndpoints.tripStartSelfie(tripId),
        data: formData,
      );
      return Map<String, dynamic>.from(response.data as Map);
    } catch (e) {
      throw Exception('Failed to upload start selfie: $e');
    }
  }

  Future<Map<String, dynamic>> startTrip(int tripId) async {
    try {
      final response = await _dio.post(ApiEndpoints.tripStart(tripId));
      return Map<String, dynamic>.from(response.data as Map);
    } catch (e) {
      throw Exception('Failed to start trip: $e');
    }
  }

  Future<Map<String, dynamic>> delayTrip(
    int tripId, {
    required String reason,
    int? estimatedDelayMinutes,
  }) async {
    try {
      final response = await _dio.post(
        ApiEndpoints.tripDelay(tripId),
        data: {
          'reason': reason,
          if (estimatedDelayMinutes != null) 'estimated_delay_minutes': estimatedDelayMinutes,
        },
      );
      return Map<String, dynamic>.from(response.data as Map);
    } catch (e) {
      throw Exception('Failed to report delay: $e');
    }
  }

  Future<Map<String, dynamic>> completeTrip(int tripId) async {
    try {
      final response = await _dio.post(ApiEndpoints.tripComplete(tripId));
      return Map<String, dynamic>.from(response.data as Map);
    } catch (e) {
      throw Exception('Failed to complete trip: $e');
    }
  }

  Future<Map<String, dynamic>> pauseTrip(int tripId) async {
    try {
      final response = await _dio.post(ApiEndpoints.tripPause(tripId));
      return Map<String, dynamic>.from(response.data as Map);
    } catch (e) {
      throw Exception('Failed to pause trip: $e');
    }
  }

  Future<Map<String, dynamic>> resumeTrip(int tripId) async {
    try {
      final response = await _dio.post(ApiEndpoints.tripResume(tripId));
      return Map<String, dynamic>.from(response.data as Map);
    } catch (e) {
      throw Exception('Failed to resume trip: $e');
    }
  }

  Future<Map<String, dynamic>> getTripDetail(int tripId) async {
    try {
      final response = await _dio.get(ApiEndpoints.tripDetail(tripId));
      return Map<String, dynamic>.from(response.data as Map);
    } catch (e) {
      throw Exception('Failed to get trip details: $e');
    }
  }

  Future<Map<String, dynamic>> reportDeviationExplanation(
    int tripId, {
    required String reason,
    String? notes,
    double? currentLat,
    double? currentLng,
  }) async {
    try {
      final response = await _dio.post(
        ApiEndpoints.tripDeviation(tripId),
        data: {
          'reason_category': reason,
          'reason': reason,
          if (notes != null && notes.isNotEmpty) 'notes': notes,
          if (currentLat != null) 'current_lat': currentLat,
          if (currentLng != null) 'current_lng': currentLng,
        },
      );
      return Map<String, dynamic>.from(response.data as Map);
    } catch (e) {
      throw Exception('Failed to report deviation: $e');
    }
  }

  Future<Map<String, dynamic>?> getActiveRoute(int tripId) async {
    try {
      final response = await _dio.get(ApiEndpoints.tripActiveRoute(tripId));
      if (response.data is Map) {
        return Map<String, dynamic>.from(response.data as Map);
      }
      return null;
    } catch (_) {
      return null;
    }
  }
}
