import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../../core/network/api_client.dart';

final fleetExpenseRepositoryProvider = Provider<FleetExpenseRepository>((ref) {
  final apiClient = ref.watch(apiClientProvider);
  return FleetExpenseRepository(apiClient.dio);
});

class FleetExpenseRepository {
  final Dio _dio;

  FleetExpenseRepository(this._dio);

  Future<List<Map<String, dynamic>>> listFleetExpenses({
    String? status,
    String? category,
    String? search,
  }) async {
    try {
      final queryParams = <String, dynamic>{};
      if (status != null && status.isNotEmpty && status != 'ALL') {
        queryParams['status'] = status.toUpperCase();
      }
      if (category != null && category.isNotEmpty && category != 'ALL') {
        queryParams['category'] = category.toUpperCase();
      }
      if (search != null && search.trim().isNotEmpty) {
        queryParams['search'] = search.trim();
      }
      final response = await _dio.get(
        '/api/v1/expenses/search',
        queryParameters: queryParams,
      );
      return List<Map<String, dynamic>>.from(response.data);
    } on DioException catch (e) {
      if (e.response?.statusCode == 404) {
        final fallback = await _dio.get('/api/v1/expenses');
        return List<Map<String, dynamic>>.from(fallback.data);
      }
      final detail = e.response?.data is Map ? e.response?.data['detail'] : e.message;
      throw Exception('Failed to fetch fleet expenses: $detail');
    } catch (e) {
      throw Exception('Failed to fetch fleet expenses: $e');
    }
  }

  Future<Map<String, dynamic>> getExpense(int expenseId) async {
    try {
      final response = await _dio.get('/api/v1/expenses/$expenseId');
      return Map<String, dynamic>.from(response.data);
    } catch (e) {
      throw Exception('Failed to load expense detail: $e');
    }
  }

  Future<Map<String, dynamic>> getExpenseAnalytics() async {
    try {
      final response = await _dio.get('/api/v1/expenses/analytics');
      return Map<String, dynamic>.from(response.data);
    } catch (_) {
      final response = await _dio.get('/api/v1/owner/dashboard/expense-analytics');
      return Map<String, dynamic>.from(response.data);
    }
  }

  Future<Map<String, dynamic>> approveExpense(
    int expenseId, {
    double? approvedAmount,
    String? reviewerNotes,
  }) async {
    try {
      final payload = <String, dynamic>{};
      if (approvedAmount != null) {
        payload['approved_amount'] = approvedAmount;
      }
      if (reviewerNotes != null && reviewerNotes.trim().isNotEmpty) {
        payload['reviewer_notes'] = reviewerNotes.trim();
      }
      final response = await _dio.post(
        '/api/v1/expenses/$expenseId/approve',
        data: payload,
      );
      return Map<String, dynamic>.from(response.data);
    } on DioException catch (e) {
      final detail = e.response?.data is Map ? e.response?.data['detail'] : e.message;
      throw Exception('Failed to approve expense: $detail');
    }
  }

  Future<Map<String, dynamic>> rejectExpense(
    int expenseId, {
    required String rejectionReason,
  }) async {
    try {
      final response = await _dio.post(
        '/api/v1/expenses/$expenseId/reject',
        data: {'rejection_reason': rejectionReason.trim()},
      );
      return Map<String, dynamic>.from(response.data);
    } on DioException catch (e) {
      final detail = e.response?.data is Map ? e.response?.data['detail'] : e.message;
      throw Exception('Failed to reject expense: $detail');
    }
  }

  Future<Map<String, dynamic>> requestCorrection(
    int expenseId, {
    required String correctionNotes,
  }) async {
    try {
      final response = await _dio.post(
        '/api/v1/expenses/$expenseId/request-correction',
        data: {'correction_notes': correctionNotes.trim()},
      );
      return Map<String, dynamic>.from(response.data);
    } on DioException catch (e) {
      final detail = e.response?.data is Map ? e.response?.data['detail'] : e.message;
      throw Exception('Failed to request correction: $detail');
    }
  }

  Future<Map<String, dynamic>> payExpense(
    int expenseId, {
    required String paymentReference,
    String paymentMethod = 'BANK_TRANSFER',
    String? paymentNotes,
  }) async {
    try {
      final response = await _dio.post(
        '/api/v1/expenses/$expenseId/pay',
        data: {
          'payment_reference': paymentReference.trim(),
          'payment_status': 'PAID',
          'payment_method': paymentMethod,
          if (paymentNotes != null && paymentNotes.trim().isNotEmpty)
            'payment_notes': paymentNotes.trim(),
        },
      );
      return Map<String, dynamic>.from(response.data);
    } on DioException catch (e) {
      final detail = e.response?.data is Map ? e.response?.data['detail'] : e.message;
      throw Exception('Failed to record payment: $detail');
    }
  }

  Future<Map<String, dynamic>> cancelExpense(
    int expenseId, {
    String cancellationReason = 'Cancelled by owner',
  }) async {
    try {
      final response = await _dio.post(
        '/api/v1/expenses/$expenseId/cancel',
        data: {'cancellation_reason': cancellationReason.trim()},
      );
      return Map<String, dynamic>.from(response.data);
    } on DioException catch (e) {
      final detail = e.response?.data is Map ? e.response?.data['detail'] : e.message;
      throw Exception('Failed to cancel expense: $detail');
    }
  }

  Future<List<Map<String, dynamic>>> getExpenseHistory(int expenseId) async {
    try {
      final response = await _dio.get('/api/v1/expenses/$expenseId/history');
      return List<Map<String, dynamic>>.from(response.data);
    } catch (_) {
      return [];
    }
  }

  Future<Map<String, dynamic>> uploadReceipt(String filePath) async {
    try {
      final formData = FormData.fromMap({
        'file': await MultipartFile.fromFile(
          filePath,
          filename: filePath.split(RegExp(r'[/\\]')).last,
        ),
      });
      final response = await _dio.post(
        '/api/v1/expenses/receipt/upload',
        data: formData,
      );
      return Map<String, dynamic>.from(response.data);
    } on DioException catch (e) {
      final detail = e.response?.data is Map ? e.response?.data['detail'] : e.message;
      throw Exception('Failed to upload receipt: $detail');
    }
  }

  Future<Map<String, dynamic>> uploadReceiptForOCR(String filePath) async {
    try {
      final formData = FormData.fromMap({
        'file': await MultipartFile.fromFile(
          filePath,
          filename: filePath.split(RegExp(r'[/\\]')).last,
        ),
      });
      final response = await _dio.post(
        '/api/v1/driver-app/expenses/ocr',
        data: formData,
      );
      return Map<String, dynamic>.from(response.data);
    } catch (e) {
      throw Exception('Failed to process receipt OCR: $e');
    }
  }

  Future<Map<String, dynamic>> createExpense(Map<String, dynamic> payload) async {
    try {
      final response = await _dio.post(
        '/api/v1/expenses',
        data: payload,
      );
      return Map<String, dynamic>.from(response.data);
    } on DioException catch (e) {
      final detail = e.response?.data is Map ? e.response?.data['detail'] : e.message;
      throw Exception('Failed to submit expense: $detail');
    }
  }

  Future<List<Map<String, dynamic>>> listWalletTransactions() async {
    try {
      final response = await _dio.get('/api/v1/owner/dashboard/wallet-transactions');
      return List<Map<String, dynamic>>.from(response.data);
    } catch (e) {
      throw Exception('Failed to fetch wallet transactions: $e');
    }
  }
}
