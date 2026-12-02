import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../core/network/api_client.dart';
import 'trip_intelligence_models.dart';

final tripIntelligenceRepositoryProvider = Provider<TripIntelligenceRepository>((ref) {
  final apiClient = ref.watch(apiClientProvider);
  return TripIntelligenceRepository(apiClient.dio);
});

class TripIntelligenceRepository {
  TripIntelligenceRepository(this._dio);
  final Dio _dio;

  Future<PreTripIntelligenceResponse> evaluateTripIntelligence(Map<String, dynamic> payload) async {
    final response = await _dio.post(
      '/api/v1/trips/intelligence/evaluate',
      data: payload,
    );
    return PreTripIntelligenceResponse.fromJson(Map<String, dynamic>.from(response.data as Map));
  }

  Future<LiveTripIntelligenceResponse> getLiveTripIntelligence(int tripId) async {
    final response = await _dio.get('/api/v1/trips/$tripId/intelligence/live');
    return LiveTripIntelligenceResponse.fromJson(Map<String, dynamic>.from(response.data as Map));
  }

  Future<PostTripIntelligenceResponse> getTripIntelligence(int tripId) async {
    final response = await _dio.get('/api/v1/trips/$tripId/intelligence');
    return PostTripIntelligenceResponse.fromJson(Map<String, dynamic>.from(response.data as Map));
  }

  Future<PreTripIntelligenceResponse> getPreTripIntelligenceSnapshot(int tripId) async {
    final response = await _dio.get('/api/v1/trips/$tripId/intelligence/snapshot');
    return PreTripIntelligenceResponse.fromJson(Map<String, dynamic>.from(response.data as Map));
  }
}
