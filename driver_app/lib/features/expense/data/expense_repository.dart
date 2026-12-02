import 'dart:convert';
import 'dart:io';
import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:connectivity_plus/connectivity_plus.dart';
import '../../../../core/network/api_client.dart';
import '../../../models/offline_record.dart';
import '../../../services/sync_service.dart';

final expenseRepositoryProvider = Provider<ExpenseRepository>((ref) {
  final apiClient = ref.watch(apiClientProvider);
  return ExpenseRepository(apiClient.dio);
});

class ExpenseRepository {
  ExpenseRepository(this._dio);
  final Dio _dio;

  Future<Map<String, dynamic>> processReceiptOcr(File file) async {
    try {
      final formData = FormData.fromMap({
        'file': await MultipartFile.fromFile(file.path, filename: 'receipt.jpg'),
      });
      final response = await _dio.post(
        '/api/v1/driver-app/expenses/ocr',
        data: formData,
      );
      return response.data as Map<String, dynamic>;
    } on DioException catch (e) {
      final detail = e.response?.data?['detail'] ?? 'Failed to process receipt (HTTP ${e.response?.statusCode})';
      throw Exception(detail);
    } catch (e) {
      throw Exception('Failed to process receipt: $e');
    }
  }

  Future<Map<String, dynamic>> uploadReceiptPhoto(File file) async {
    try {
      final formData = FormData.fromMap({
        'file': await MultipartFile.fromFile(file.path, filename: 'receipt.jpg'),
      });
      final response = await _dio.post(
        '/api/v1/expenses/receipt/upload',
        data: formData,
      );
      if (response.data is Map) {
        return Map<String, dynamic>.from(response.data as Map);
      }
      return {};
    } on DioException catch (e) {
      final detail = e.response?.data is Map
          ? (e.response!.data['detail'] ?? 'Upload failed')
          : 'Upload failed';
      throw Exception(detail);
    }
  }

  Future<Map<String, dynamic>> createExpense({
    required String category,
    required double amount,
    required String description,
    String? title,
    String? base64ReceiptImage,
    int? vehicleId,
    int? tripId,
    String? receiptUrl,
    // Fuel Specific
    double? fuelQuantityLiters,
    String? fuelType,
    double? pricePerLiter,
    String? fuelStation,
    double? odometerReading,
    bool? isFullTank,
    // Extensible dynamic attributes (Repair, Toll, Parking, Fine, Allowance)
    Map<String, dynamic>? expenseMetadata,
  }) async {
    final idempotencyKey = 'mob_${DateTime.now().millisecondsSinceEpoch}_${amount.toInt()}';
    final payload = <String, dynamic>{
      'category': category.toUpperCase(),
      'amount': amount,
      'description': description,
      'idempotency_key': idempotencyKey,
    };

    if (title != null && title.isNotEmpty) payload['title'] = title;
    if (vehicleId != null) payload['vehicle_id'] = vehicleId;
    if (tripId != null) payload['trip_id'] = tripId;
    if (receiptUrl != null && receiptUrl.isNotEmpty) {
      payload['receipt_url'] = receiptUrl;
      payload['receipt_reference'] = receiptUrl;
    } else if (base64ReceiptImage != null && base64ReceiptImage.isNotEmpty) {
      payload['receipt_url'] = 'data:image/jpeg;base64,$base64ReceiptImage';
      payload['receipt_reference'] = payload['receipt_url'];
    }

    if (fuelQuantityLiters != null) {
      payload['fuel_quantity_liters'] = fuelQuantityLiters;
      payload['fuel_liters'] = fuelQuantityLiters;
    }
    if (fuelType != null) payload['fuel_type'] = fuelType;
    if (pricePerLiter != null) payload['price_per_liter'] = pricePerLiter;
    if (fuelStation != null && fuelStation.isNotEmpty) payload['fuel_station'] = fuelStation;
    if (odometerReading != null) {
      payload['odometer_reading'] = odometerReading;
      payload['odometer'] = odometerReading;
    }
    if (isFullTank != null) payload['is_full_tank'] = isFullTank;
    if (expenseMetadata != null && expenseMetadata.isNotEmpty) {
      payload['expense_metadata'] = expenseMetadata;
    }

    Future<Map<String, dynamic>> queueOffline() async {
      final syncService = await SyncService.init();
      final expense = OfflineExpense(
        amount: amount,
        category: category.toUpperCase(),
        description: description,
        isSynced: false,
        base64ReceiptImage: base64ReceiptImage ?? '',
        payloadJson: jsonEncode(payload),
        idempotencyKey: idempotencyKey,
        createdAt: DateTime.now(),
      );
      await syncService.saveExpense(expense);
      return {'status': 'queued', 'message': 'Saved offline. Will sync automatically when connected.'};
    }

    try {
      final connectivityResult = await Connectivity().checkConnectivity();
      final isOffline = connectivityResult.isEmpty ||
          (connectivityResult.length == 1 && connectivityResult.contains(ConnectivityResult.none));
      if (isOffline) {
        return await queueOffline();
      }

      final response = await _dio.post('/api/v1/driver-app/expenses', data: payload);
      return response.data as Map<String, dynamic>;
    } on DioException catch (e) {
      if (e.type == DioExceptionType.connectionError ||
          e.type == DioExceptionType.connectionTimeout ||
          e.type == DioExceptionType.receiveTimeout) {
        return await queueOffline();
      }
      final detail = e.response?.data?['detail'] ?? 'Failed to submit expense (HTTP ${e.response?.statusCode})';
      throw Exception(detail);
    } catch (e) {
      throw Exception('Failed to create expense: $e');
    }
  }

  Future<Map<String, dynamic>> updateAndResubmitExpense(
    int expenseId,
    Map<String, dynamic> payload,
  ) async {
    try {
      final response = await _dio.patch('/api/v1/expenses/$expenseId', data: payload);
      return response.data as Map<String, dynamic>;
    } on DioException catch (e) {
      final detail = e.response?.data?['detail'] ?? 'Failed to update expense (HTTP ${e.response?.statusCode})';
      throw Exception(detail);
    } catch (e) {
      throw Exception('Failed to update expense: $e');
    }
  }

  Future<List<Map<String, dynamic>>> listDriverExpenses() async {
    try {
      final syncService = await SyncService.init();
      final connectivityResult = await Connectivity().checkConnectivity();
      final isOffline = connectivityResult.isEmpty ||
          (connectivityResult.length == 1 && connectivityResult.contains(ConnectivityResult.none));
      if (!isOffline) {
        try {
          await syncService.syncPendingRecords();
        } catch (_) {}
      }

      final offlineExpenses = await syncService.getPendingExpenses();
      final localData = offlineExpenses.map((e) => {
        'id': 'offline_${e.id}',
        'business_id': 'QUEUED_OFFLINE',
        'category': e.category,
        'title': e.description,
        'amount': e.amount,
        'description': e.description,
        'status': 'QUEUED_OFFLINE',
        'expense_date': e.createdAt.toIso8601String(),
        'is_offline': true,
      }).toList();

      try {
        final response = await _dio.get('/api/v1/expenses/driver/my-expenses');
        final serverList = (response.data as List).cast<Map<String, dynamic>>();
        return [...localData, ...serverList];
      } catch (networkError) {
        if (localData.isNotEmpty) {
          return localData;
        }
        rethrow;
      }
    } catch (e) {
      throw Exception('Failed to load expenses: $e');
    }
  }
}
