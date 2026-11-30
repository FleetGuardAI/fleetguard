import 'dart:io';
import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../../core/network/api_client.dart';
import 'package:connectivity_plus/connectivity_plus.dart';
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
    try {
      final connectivityResult = await (Connectivity().checkConnectivity());
      if (connectivityResult == ConnectivityResult.none) {
        // Offline → Save to sqflite queue
        final syncService = await SyncService.init();
        final expense = OfflineExpense(
          amount: amount,
          category: category,
          description: description,
          isSynced: false,
          base64ReceiptImage: base64ReceiptImage ?? '',
          createdAt: DateTime.now(),
        );
        await syncService.saveExpense(expense);
        return {'status': 'queued', 'message': 'Saved offline. Will sync when connected.'};
      }

      // Online
      final payload = <String, dynamic>{
        'category': category.toUpperCase(),
        'amount': amount,
        'description': description,
      };

      if (title != null && title.isNotEmpty) payload['title'] = title;
      if (vehicleId != null) payload['vehicle_id'] = vehicleId;
      if (tripId != null) payload['trip_id'] = tripId;
      if (receiptUrl != null && receiptUrl.isNotEmpty) {
        payload['receipt_url'] = receiptUrl;
        payload['receipt_reference'] = receiptUrl;
      }

      // Fuel specific
      if (fuelQuantityLiters != null) payload['fuel_quantity_liters'] = fuelQuantityLiters;
      if (fuelType != null) payload['fuel_type'] = fuelType;
      if (pricePerLiter != null) payload['price_per_liter'] = pricePerLiter;
      if (fuelStation != null) payload['fuel_station'] = fuelStation;
      if (odometerReading != null) payload['odometer_reading'] = odometerReading;
      if (isFullTank != null) payload['is_full_tank'] = isFullTank;

      // Dynamic category metadata
      if (expenseMetadata != null && expenseMetadata.isNotEmpty) {
        payload['expense_metadata'] = expenseMetadata;
      }

      final response = await _dio.post('/api/v1/driver-app/expenses', data: payload);
      return response.data as Map<String, dynamic>;
    } on DioException catch (e) {
      final detail = e.response?.data?['detail'] ?? 'Failed to submit expense (HTTP ${e.response?.statusCode})';
      throw Exception(detail);
    } catch (e) {
      throw Exception('Failed to create expense: $e');
    }
  }

  Future<List<Map<String, dynamic>>> listDriverExpenses() async {
    try {
      final syncService = await SyncService.init();
      final offlineExpenses = await syncService.getPendingExpenses();

      final localData = offlineExpenses.map((e) => {
        'id': 'offline_${e.id}',
        'business_id': 'QUEUED_OFFLINE',
        'category': e.category,
        'amount': e.amount,
        'description': e.description,
        'status': 'QUEUED_OFFLINE',
        'expense_date': e.createdAt.toIso8601String(),
        'is_offline': true,
      }).toList();

      try {
        final response = await _dio.get('/api/v1/driver-app/expenses');
        final serverList = (response.data as List).cast<Map<String, dynamic>>();
        return [...localData, ...serverList];
      } catch (networkError) {
        // If offline or network error, return local queued items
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
