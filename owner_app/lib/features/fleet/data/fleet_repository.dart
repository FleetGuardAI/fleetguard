import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../core/network/api_client.dart';

final fleetRepositoryProvider = Provider<FleetRepository>((ref) {
  final apiClient = ref.watch(apiClientProvider);
  return FleetRepository(apiClient.dio);
});

class Vehicle {
  final int id;
  final String licensePlate;
  final String make;
  final String model;
  final String status;

  Vehicle({required this.id, required this.licensePlate, required this.make, required this.model, required this.status});

  factory Vehicle.fromJson(Map<String, dynamic> json) {
    return Vehicle(
      id: json['id'],
      licensePlate: json['license_plate'] ?? '',
      make: json['make'] ?? '',
      model: json['model'] ?? '',
      status: json['status'] ?? 'UNKNOWN',
    );
  }
}

class Driver {
  final int id;
  final String name;
  final String phoneNumber;
  final String status;

  Driver({required this.id, required this.name, required this.phoneNumber, required this.status});

  factory Driver.fromJson(Map<String, dynamic> json) {
    return Driver(
      id: json['id'],
      name: json['name'] ?? '',
      phoneNumber: json['phone_number'] ?? '',
      status: json['status'] ?? 'UNKNOWN',
    );
  }
}

class FleetRepository {
  final Dio _dio;

  FleetRepository(this._dio);

  Future<String> generateInviteQR(String label, {int maxUses = 1, int expiresInDays = 7}) async {
    try {
      final response = await _dio.post('/api/v1/fleet/invite', data: {
        'label': label,
        'max_uses': maxUses,
        'expires_in_days': expiresInDays,
      });
      return response.data['qr_data']; // This is the fleetguard://invite?token=... URL
    } catch (e) {
      throw Exception('Failed to generate invite: $e');
    }
  }

  Future<Map<String, dynamic>> uploadRCForOCR(String filePath) async {
    try {
      final formData = FormData.fromMap({
        'file': await MultipartFile.fromFile(filePath),
      });
      final response = await _dio.post('/api/v1/documents/ocr/rc', data: formData);
      return response.data['data'] as Map<String, dynamic>;
    } on DioException catch (e) {
      final msg = e.response?.data?['detail'] ?? e.response?.data ?? e.message;
      throw Exception('$msg');
    } catch (e) {
      throw Exception('Failed to process OCR: $e');
    }
  }

  Future<Map<String, dynamic>> uploadLicenseForOCR(String filePath) async {
    try {
      final formData = FormData.fromMap({
        'file': await MultipartFile.fromFile(filePath),
      });
      final response = await _dio.post('/api/v1/documents/ocr/license', data: formData);
      return response.data['data'] as Map<String, dynamic>;
    } on DioException catch (e) {
      final msg = e.response?.data?['detail'] ?? e.response?.data ?? e.message;
      throw Exception('$msg');
    } catch (e) {
      throw Exception('Failed to process OCR: $e');
    }
  }

  Future<List<Vehicle>> getVehicles({String? search, String? status}) async {
    try {
      final Map<String, dynamic> queryParameters = {};
      if (search != null && search.isNotEmpty) queryParameters['search'] = search;
      if (status != null && status != 'ALL') queryParameters['status'] = status;
      
      final response = await _dio.get(
        '/api/v1/vehicles',
        queryParameters: queryParameters,
      );
      return (response.data as List).map((x) => Vehicle.fromJson(x)).toList();
    } catch (e) {
      throw Exception('Failed to load vehicles: $e');
    }
  }

  Future<void> addVehicle(Map<String, dynamic> data) async {
    try {
      await _dio.post('/api/v1/vehicles', data: data);
    } on DioException catch (e) {
      final msg = e.response?.data ?? e.message;
      throw Exception('Failed to add vehicle: $msg');
    } catch (e) {
      throw Exception('Failed to add vehicle: $e');
    }
  }

  Future<List<Driver>> getDrivers() async {
    try {
      final response = await _dio.get('/api/v1/drivers');
      return (response.data as List).map((x) => Driver.fromJson(x)).toList();
    } catch (e) {
      throw Exception('Failed to load drivers: $e');
    }
  }

  Future<void> addDriver(Map<String, dynamic> data) async {
    try {
      await _dio.post('/api/v1/drivers', data: data);
    } catch (e) {
      throw Exception('Failed to add driver: $e');
    }
  }

  Future<List<HardwareAsset>> getHardwareAssets() async {
    try {
      final response = await _dio.get('/api/v1/assets');
      return (response.data as List).map((x) => HardwareAsset.fromJson(x)).toList();
    } catch (e) {
      throw Exception('Failed to load hardware assets: $e');
    }
  }

  Future<Map<String, dynamic>> getVehicleInsights(int vehicleId) async {
    try {
      final response = await _dio.get('/api/v1/owner/dashboard/vehicle/$vehicleId/insights');
      return response.data as Map<String, dynamic>;
    } catch (e) {
      throw Exception('Failed to load vehicle insights: $e');
    }
  }

  Future<Map<String, dynamic>> getDriverDetail(int driverId) async {
    final response = await _dio.get('/api/v1/drivers/$driverId');
    return Map<String, dynamic>.from(response.data as Map);
  }

  Future<Map<String, dynamic>> approveDriver(int driverId, String action, {String? reason}) async {
    final response = await _dio.post(
      '/api/v1/drivers/$driverId/approve',
      data: {
        'action': action,
        if (reason != null && reason.isNotEmpty) 'reason': reason,
      },
    );
    return Map<String, dynamic>.from(response.data as Map);
  }

  Future<Map<String, dynamic>> updateDriverStatus(int driverId, String status, {String? reason}) async {
    final response = await _dio.post(
      '/api/v1/drivers/$driverId/status',
      data: {
        'status': status,
        if (reason != null && reason.isNotEmpty) 'reason': reason,
      },
    );
    return Map<String, dynamic>.from(response.data as Map);
  }

  Future<List<Map<String, dynamic>>> listFleetTransfers() async {
    final response = await _dio.get('/api/v1/drivers/fleet-transfers');
    return response.data is List
        ? (response.data as List).whereType<Map>().map((e) => Map<String, dynamic>.from(e)).toList()
        : [];
  }

  Future<void> decideFleetTransfer(int transferId, bool approve) async {
    final endpoint = approve
        ? '/api/v1/drivers/fleet-transfers/$transferId/approve'
        : '/api/v1/drivers/fleet-transfers/$transferId/reject';
    await _dio.post(endpoint);
  }
}


class HardwareAsset {
  final int id;
  final String businessId;
  final String model;
  final String assetType;
  final String operationalStatus;
  final String installationStatus;
  final int? currentVehicleId;

  HardwareAsset({
    required this.id,
    required this.businessId,
    required this.model,
    required this.assetType,
    required this.operationalStatus,
    required this.installationStatus,
    this.currentVehicleId,
  });

  factory HardwareAsset.fromJson(Map<String, dynamic> json) {
    return HardwareAsset(
      id: json['id'],
      businessId: json['business_id'] ?? 'N/A',
      model: json['model'] ?? 'Unknown',
      assetType: json['asset_type'] ?? 'HARDWARE',
      operationalStatus: json['operational_status'] ?? 'UNKNOWN',
      installationStatus: json['installation_status'] ?? 'UNKNOWN',
      currentVehicleId: json['current_vehicle_id'],
    );
  }
}
