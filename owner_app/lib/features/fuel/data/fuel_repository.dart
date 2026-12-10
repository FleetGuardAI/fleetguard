import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../core/network/api_client.dart';

final fuelRepositoryProvider = Provider<FuelRepository>((ref) {
  return FuelRepository(ref.watch(apiClientProvider).dio);
});

final fuelDashboardProvider =
    FutureProvider<Map<String, dynamic>>((ref) async {
  return ref.watch(fuelRepositoryProvider).getDashboard();
});

final fuelTransactionsProvider = FutureProvider<List<dynamic>>((ref) async {
  return ref.watch(fuelRepositoryProvider).getTransactions();
});

final fuelAlertsProvider = FutureProvider<List<dynamic>>((ref) async {
  return ref.watch(fuelRepositoryProvider).getAlerts();
});

class FuelRepository {
  final Dio _dio;
  FuelRepository(this._dio);

  Future<Map<String, dynamic>> getDashboard({String period = '30d'}) async {
    try {
      final res = await _dio.get(
        '/api/v1/fuel/dashboard',
        queryParameters: {'period': period},
      );
      return Map<String, dynamic>.from(res.data as Map);
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<List<dynamic>> getTransactions({int? vehicleId}) async {
    try {
      final res = await _dio.get(
        '/api/v1/fuel/transactions',
        queryParameters: {
          'limit': 100,
          if (vehicleId != null) 'vehicle_id': vehicleId,
        },
      );
      return res.data is List ? res.data as List : const [];
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<void> addFuelTransaction(Map<String, dynamic> payload) async {
    try {
      await _dio.post('/api/v1/fuel/transactions', data: payload);
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<List<dynamic>> getAlerts() async {
    try {
      final res = await _dio.get('/api/v1/fuel/alerts', queryParameters: {'days': 30});
      return res.data is List ? res.data as List : const [];
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<void> acknowledgeAlert(int alertId) async {
    try {
      await _dio.post('/api/v1/fuel/alerts/$alertId/acknowledge');
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<void> resolveAlert(int alertId, {String? notes}) async {
    try {
      await _dio.post(
        '/api/v1/fuel/alerts/$alertId/resolve',
        data: {if (notes != null && notes.isNotEmpty) 'notes': notes},
      );
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }
}
