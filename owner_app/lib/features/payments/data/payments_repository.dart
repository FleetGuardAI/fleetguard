import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../core/network/api_client.dart';

final paymentsRepositoryProvider = Provider<PaymentsRepository>((ref) {
  return PaymentsRepository(ref.watch(apiClientProvider).dio);
});

final paymentsAnalyticsProvider =
    FutureProvider<Map<String, dynamic>>((ref) async {
  return ref.watch(paymentsRepositoryProvider).getAnalytics();
});

final paymentsTransactionsProvider =
    FutureProvider<List<dynamic>>((ref) async {
  return ref.watch(paymentsRepositoryProvider).getTransactions();
});

final payoutsQueueProvider = FutureProvider<List<dynamic>>((ref) async {
  return ref.watch(paymentsRepositoryProvider).getPayoutRequests();
});

final driverAdvancesProvider = FutureProvider<List<dynamic>>((ref) async {
  return ref.watch(paymentsRepositoryProvider).getAdvances();
});

final paymentVendorsProvider = FutureProvider<List<dynamic>>((ref) async {
  return ref.watch(paymentsRepositoryProvider).getVendors();
});

class PaymentsRepository {
  final Dio _dio;
  PaymentsRepository(this._dio);

  Future<Map<String, dynamic>> getAnalytics() async {
    try {
      final res = await _dio.get('/api/v1/payments/analytics');
      return Map<String, dynamic>.from(res.data as Map);
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<List<dynamic>> getTransactions() async {
    try {
      final res = await _dio.get('/api/v1/payments/transactions');
      if (res.data is Map && res.data['transactions'] is List) {
        return res.data['transactions'] as List;
      }
      if (res.data is Map && res.data['items'] is List) {
        return res.data['items'] as List;
      }
      return res.data is List ? res.data as List : const [];
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<void> createTransaction(Map<String, dynamic> payload) async {
    try {
      await _dio.post('/api/v1/payments/transactions', data: payload);
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<void> uploadProof(int txId, String filePath) async {
    try {
      final form = FormData.fromMap({
        'file': await MultipartFile.fromFile(filePath),
      });
      await _dio.post('/api/v1/payments/transactions/$txId/proof', data: form);
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<List<dynamic>> getPayoutRequests() async {
    try {
      final res = await _dio.get('/api/v1/payments/payouts');
      if (res.data is Map && res.data['payouts'] is List) {
        return res.data['payouts'] as List;
      }
      if (res.data is Map && res.data['requests'] is List) {
        return res.data['requests'] as List;
      }
      return res.data is List ? res.data as List : const [];
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<void> approvePayout(int id) async {
    try {
      await _dio.post('/api/v1/payments/payouts/$id/approve');
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<void> rejectPayout(int id, String reason) async {
    try {
      await _dio.post(
        '/api/v1/payments/payouts/$id/reject',
        data: {'reason': reason, 'rejection_reason': reason},
      );
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<List<dynamic>> getAdvances() async {
    try {
      final res = await _dio.get('/api/v1/payments/advances');
      if (res.data is Map && res.data['advances'] is List) {
        return res.data['advances'] as List;
      }
      return res.data is List ? res.data as List : const [];
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<void> createAdvance(Map<String, dynamic> payload) async {
    try {
      await _dio.post('/api/v1/payments/advances', data: payload);
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<void> settleAdvance(int id, double amount, {String? notes}) async {
    try {
      await _dio.post(
        '/api/v1/payments/advances/$id/settle',
        data: {
          'amount': amount,
          if (notes != null && notes.isNotEmpty) 'remarks': notes,
        },
      );
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<List<dynamic>> getVendors() async {
    try {
      final res = await _dio.get('/api/v1/payments/vendors');
      if (res.data is Map && res.data['vendors'] is List) {
        return res.data['vendors'] as List;
      }
      return res.data is List ? res.data as List : const [];
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<void> createVendor(Map<String, dynamic> payload) async {
    try {
      await _dio.post('/api/v1/payments/vendors', data: payload);
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }
}
