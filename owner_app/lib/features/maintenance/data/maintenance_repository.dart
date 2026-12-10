import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../../core/network/api_client.dart';

final ownerMaintenanceRepositoryProvider = Provider<OwnerMaintenanceRepository>((ref) {
  final apiClient = ref.watch(apiClientProvider);
  return OwnerMaintenanceRepository(apiClient.dio);
});

class OwnerMaintenanceRepository {
  final Dio _dio;

  OwnerMaintenanceRepository(this._dio);

  Future<Map<String, dynamic>> getAnalytics() async {
    final response = await _dio.get('/api/v1/maintenance/analytics');
    return Map<String, dynamic>.from(response.data);
  }

  Future<List<Map<String, dynamic>>> listMaintenanceRecords({String? status}) async {
    final query = <String, dynamic>{};
    if (status != null && status.isNotEmpty && status != 'ALL') {
      query['status'] = status;
    }
    final response = await _dio.get('/api/v1/maintenance', queryParameters: query);
    return List<Map<String, dynamic>>.from(response.data);
  }

  Future<Map<String, dynamic>> createMaintenanceRecord(Map<String, dynamic> payload) async {
    try {
      final response = await _dio.post('/api/v1/maintenance', data: payload);
      return Map<String, dynamic>.from(response.data);
    } on DioException catch (e) {
      final detail = e.response?.data is Map ? e.response?.data['detail'] : e.message;
      throw Exception('Failed to schedule service: $detail');
    }
  }

  Future<Map<String, dynamic>> completeMaintenanceRecord(
    int maintenanceId,
    Map<String, dynamic> payload,
  ) async {
    try {
      final response = await _dio.post(
        '/api/v1/maintenance/$maintenanceId/complete',
        data: payload,
      );
      return Map<String, dynamic>.from(response.data);
    } on DioException catch (e) {
      final detail = e.response?.data is Map ? e.response?.data['detail'] : e.message;
      throw Exception('Failed to complete job: $detail');
    }
  }

  Future<List<Map<String, dynamic>>> listSchedules() async {
    final response = await _dio.get('/api/v1/maintenance/schedules');
    return List<Map<String, dynamic>>.from(response.data);
  }

  Future<Map<String, dynamic>> createSchedule(Map<String, dynamic> payload) async {
    try {
      final response = await _dio.post('/api/v1/maintenance/schedules', data: payload);
      return Map<String, dynamic>.from(response.data as Map);
    } on DioException catch (e) {
      final detail = e.response?.data is Map ? e.response?.data['detail'] : e.message;
      throw Exception('Failed to create schedule: $detail');
    }
  }

  Future<List<Map<String, dynamic>>> listInventory() async {
    final response = await _dio.get('/api/v1/maintenance/inventory');
    if (response.data is Map && response.data['items'] is List) {
      return List<Map<String, dynamic>>.from(response.data['items'] as List);
    }
    return response.data is List
        ? List<Map<String, dynamic>>.from(response.data as List)
        : const [];
  }

  Future<void> adjustPartStock(int partId, Map<String, dynamic> payload) async {
    await _dio.post('/api/v1/maintenance/inventory/$partId/stock', data: payload);
  }

  Future<Map<String, dynamic>> evaluateDue() async {
    final response = await _dio.post('/api/v1/maintenance/evaluate-due');
    return Map<String, dynamic>.from(response.data);
  }

  Future<List<Map<String, dynamic>>> listBreakdowns({String? status}) async {
    final query = <String, dynamic>{};
    if (status != null && status.isNotEmpty && status != 'ALL') {
      query['status'] = status;
    }
    final response = await _dio.get('/api/v1/maintenance/breakdowns', queryParameters: query);
    return List<Map<String, dynamic>>.from(response.data);
  }

  Future<Map<String, dynamic>> updateBreakdown(
    int ticketId,
    Map<String, dynamic> payload,
  ) async {
    try {
      final response = await _dio.patch(
        '/api/v1/maintenance/breakdowns/$ticketId',
        data: payload,
      );
      return Map<String, dynamic>.from(response.data);
    } on DioException catch (e) {
      final detail = e.response?.data is Map ? e.response?.data['detail'] : e.message;
      throw Exception('Failed to update breakdown: $detail');
    }
  }
}
