import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../../core/network/api_client.dart';

final analyticsRepositoryProvider = Provider<AnalyticsRepository>((ref) {
  return AnalyticsRepository(ref.watch(apiClientProvider).dio);
});

class AnalyticsRepository {
  final Dio _dio;

  AnalyticsRepository(this._dio);

  Future<Map<String, dynamic>> getOverview({
    String period = '30d',
    String? startDate,
    String? endDate,
    int? vehicleId,
    int? driverId,
    String grouping = 'month',
  }) async {
    try {
      final res = await _dio.get(
        '/api/v1/analytics/overview',
        queryParameters: {
          'period': period,
          'grouping': grouping,
          if (startDate != null) 'start_date': startDate,
          if (endDate != null) 'end_date': endDate,
          if (vehicleId != null) 'vehicle_id': vehicleId,
          if (driverId != null) 'driver_id': driverId,
        },
      );
      return Map<String, dynamic>.from(res.data as Map);
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<Map<String, dynamic>> getFinancial({
    String period = '30d',
    String? startDate,
    String? endDate,
    int? vehicleId,
    int? driverId,
    String grouping = 'month',
  }) async {
    try {
      final res = await _dio.get(
        '/api/v1/analytics/financial',
        queryParameters: {
          'period': period,
          'grouping': grouping,
          if (startDate != null) 'start_date': startDate,
          if (endDate != null) 'end_date': endDate,
          if (vehicleId != null) 'vehicle_id': vehicleId,
          if (driverId != null) 'driver_id': driverId,
        },
      );
      return Map<String, dynamic>.from(res.data as Map);
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<Map<String, dynamic>> getFleetPerformance({
    String period = '30d',
    int? vehicleId,
  }) async {
    try {
      final res = await _dio.get(
        '/api/v1/analytics/fleet',
        queryParameters: {
          'period': period,
          if (vehicleId != null) 'vehicle_id': vehicleId,
        },
      );
      return Map<String, dynamic>.from(res.data as Map);
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<Map<String, dynamic>> getDriverPerformance({
    String period = '30d',
    int? driverId,
  }) async {
    try {
      final res = await _dio.get(
        '/api/v1/analytics/drivers',
        queryParameters: {
          'period': period,
          if (driverId != null) 'driver_id': driverId,
        },
      );
      return Map<String, dynamic>.from(res.data as Map);
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<Map<String, dynamic>> getFuelAnalytics({
    String period = '30d',
    int? vehicleId,
  }) async {
    try {
      final res = await _dio.get(
        '/api/v1/analytics/fuel',
        queryParameters: {
          'period': period,
          if (vehicleId != null) 'vehicle_id': vehicleId,
        },
      );
      return Map<String, dynamic>.from(res.data as Map);
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<Map<String, dynamic>> getRouteAnalytics({
    String period = '30d',
  }) async {
    try {
      final res = await _dio.get(
        '/api/v1/analytics/routes',
        queryParameters: {'period': period},
      );
      return Map<String, dynamic>.from(res.data as Map);
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<Map<String, dynamic>> getComplianceAnalytics() async {
    try {
      final res = await _dio.get('/api/v1/analytics/compliance');
      return Map<String, dynamic>.from(res.data as Map);
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<List<Map<String, dynamic>>> getReportTemplates() async {
    try {
      final res = await _dio.get('/api/v1/analytics/reports/templates');
      final list = res.data is List
          ? res.data as List
          : (res.data is Map && res.data['templates'] is List)
              ? res.data['templates'] as List
              : const [];
      return list
          .whereType<Map>()
          .map((e) => Map<String, dynamic>.from(e))
          .toList();
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<Map<String, dynamic>> generateReport({
    required String templateCode,
    String period = '30d',
    String fileFormat = 'csv',
    int? vehicleId,
    int? driverId,
  }) async {
    try {
      final res = await _dio.post(
        '/api/v1/analytics/reports/generate',
        data: {
          'template_code': templateCode,
          'period': period,
          'file_format': fileFormat,
          if (vehicleId != null) 'vehicle_id': vehicleId,
          if (driverId != null) 'driver_id': driverId,
        },
      );
      return Map<String, dynamic>.from(res.data as Map);
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }
}
