import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../core/network/api_client.dart';
import '../../../core/storage/offline_cache_service.dart';
import '../../../core/storage/secure_storage.dart';

final fleetRepositoryProvider = Provider<FleetRepository>((ref) {
  final apiClient = ref.watch(apiClientProvider);
  final cache = ref.watch(offlineCacheServiceProvider);
  return FleetRepository(apiClient.dio, cache);
});

class Vehicle {
  final int id;
  final String licensePlate;
  final String make;
  final String model;
  final int? year;
  final String status;
  final String? vehicleType;
  final String? fuelType;
  final double? tankCapacity;
  final int? driverId;
  final String? assignedDriverName;
  final String? telemetryStatus;
  final String? telemetrySource;
  final double? lastKnownLat;
  final double? lastKnownLng;
  final String? insuranceExpiry;
  final String? pucExpiry;
  final String? fitnessExpiry;
  final String? permitExpiry;
  final double? expectedMileageKmpl;
  final double? currentOdometerKm;
  final String ownershipType;
  final String? chassisNumber;
  final String? rcUrl;
  final String? vin;
  final String? engineNumber;

  const Vehicle({
    required this.id,
    required this.licensePlate,
    required this.make,
    required this.model,
    this.year,
    required this.status,
    this.vehicleType,
    this.fuelType,
    this.tankCapacity,
    this.driverId,
    this.assignedDriverName,
    this.telemetryStatus,
    this.telemetrySource,
    this.lastKnownLat,
    this.lastKnownLng,
    this.insuranceExpiry,
    this.pucExpiry,
    this.fitnessExpiry,
    this.permitExpiry,
    this.expectedMileageKmpl,
    this.currentOdometerKm,
    this.ownershipType = 'OWNED',
    this.chassisNumber,
    this.rcUrl,
    this.vin,
    this.engineNumber,
  });

  int get expiredDocCount {
    final now = DateTime.now();
    final today = DateTime(now.year, now.month, now.day);
    int expired = 0;
    for (final raw in [insuranceExpiry, pucExpiry, fitnessExpiry, permitExpiry]) {
      if (raw != null && raw.trim().isNotEmpty) {
        final d = DateTime.tryParse(raw.trim().substring(0, raw.length.clamp(0, 10)));
        if (d != null && d.isBefore(today)) expired++;
      }
    }
    return expired;
  }

  String get complianceSummary {
    if (expiredDocCount > 0) return '$expiredDocCount EXPIRED';
    final hasAny = insuranceExpiry != null ||
        pucExpiry != null ||
        fitnessExpiry != null ||
        permitExpiry != null;
    return hasAny ? 'COMPLIANT' : 'DOCS PENDING';
  }

  factory Vehicle.fromJson(Map<String, dynamic> json) {
    return Vehicle(
      id: (json['id'] as num?)?.toInt() ?? 0,
      licensePlate: (json['registration_number'] ?? json['license_plate'] ?? '').toString(),
      make: (json['make'] ?? '').toString(),
      model: (json['model'] ?? '').toString(),
      year: (json['year'] as num?)?.toInt(),
      status: (json['status'] ?? 'UNKNOWN').toString(),
      vehicleType: json['vehicle_type']?.toString(),
      fuelType: json['fuel_type']?.toString(),
      tankCapacity: (json['tank_capacity'] as num?)?.toDouble(),
      driverId: (json['driver_id'] as num?)?.toInt(),
      assignedDriverName: json['assigned_driver_name']?.toString(),
      telemetryStatus: json['telemetry_status']?.toString(),
      telemetrySource: json['telemetry_source']?.toString(),
      lastKnownLat: (json['last_known_lat'] as num?)?.toDouble(),
      lastKnownLng: (json['last_known_lng'] as num?)?.toDouble(),
      insuranceExpiry: json['insurance_expiry']?.toString(),
      pucExpiry: json['puc_expiry']?.toString(),
      fitnessExpiry: json['fitness_expiry']?.toString(),
      permitExpiry: json['permit_expiry']?.toString(),
      expectedMileageKmpl: (json['expected_mileage_kmpl'] as num?)?.toDouble(),
      currentOdometerKm:
          (json['current_odometer_km'] ?? json['current_odometer']) is num
              ? ((json['current_odometer_km'] ?? json['current_odometer']) as num)
                  .toDouble()
              : null,
      ownershipType: (json['ownership_type'] ?? 'OWNED').toString(),
      chassisNumber: (json['chassis_number'] ?? json['vin'])?.toString(),
      rcUrl: json['rc_url']?.toString(),
      vin: json['vin']?.toString(),
      engineNumber: json['engine_number']?.toString(),
    );
  }
}

class Driver {
  final int id;
  final String name;
  final String phoneNumber;
  final String status;
  final String verificationStatus;
  final String? dutyStatus;
  final String? assignedVehicle;
  final String? licenseNumber;
  final String? licenseValidUntil;
  final String? employeeId;
  final String? avatarUrl;

  const Driver({
    required this.id,
    required this.name,
    required this.phoneNumber,
    required this.status,
    this.verificationStatus = 'PENDING',
    this.dutyStatus,
    this.assignedVehicle,
    this.licenseNumber,
    this.licenseValidUntil,
    this.employeeId,
    this.avatarUrl,
  });

  factory Driver.fromJson(Map<String, dynamic> json) {
    return Driver(
      id: (json['id'] as num?)?.toInt() ?? 0,
      name: (json['name'] ?? '').toString(),
      phoneNumber: (json['phone_number'] ?? '').toString(),
      status: (json['status'] ?? 'UNKNOWN').toString(),
      verificationStatus: (json['verification_status'] ?? 'PENDING').toString(),
      dutyStatus: json['duty_status']?.toString(),
      assignedVehicle: json['assigned_vehicle']?.toString(),
      licenseNumber: json['license_number']?.toString(),
      licenseValidUntil: json['license_valid_until']?.toString(),
      employeeId: json['employee_id']?.toString(),
      avatarUrl: json['avatar_url']?.toString(),
    );
  }
}

class DriverInvite {
  final String inviteId;
  final String inviteCode;
  final String qrPayload;
  final String shareUrl;
  final String whatsappText;
  final int? vehicleId;
  final String? vehicleRegistration;
  final int maxUses;
  final int usesCount;
  final DateTime expiresAt;
  final DateTime? createdAt;

  const DriverInvite({
    required this.inviteId,
    required this.inviteCode,
    required this.qrPayload,
    required this.shareUrl,
    required this.whatsappText,
    this.vehicleId,
    this.vehicleRegistration,
    required this.maxUses,
    required this.usesCount,
    required this.expiresAt,
    this.createdAt,
  });

  factory DriverInvite.fromJson(Map<String, dynamic> json) {
    return DriverInvite(
      inviteId: (json['invite_id'] ?? '').toString(),
      inviteCode: (json['invite_code'] ?? '').toString(),
      qrPayload: (json['qr_payload'] ?? '').toString(),
      shareUrl: (json['share_url'] ?? '').toString(),
      whatsappText: (json['whatsapp_text'] ?? '').toString(),
      vehicleId: (json['vehicle_id'] as num?)?.toInt(),
      vehicleRegistration: json['vehicle_registration']?.toString(),
      maxUses: (json['max_uses'] as num?)?.toInt() ?? 1,
      usesCount: (json['uses_count'] as num?)?.toInt() ?? 0,
      expiresAt: DateTime.tryParse((json['expires_at'] ?? '').toString()) ??
          DateTime.now().toUtc().add(const Duration(hours: 24)),
      createdAt: DateTime.tryParse((json['created_at'] ?? '').toString()),
    );
  }
}

class HardwareAsset {
  final int id;
  final String businessId;
  final String model;
  final String assetType;
  final String operationalStatus;
  final String installationStatus;
  final String connectionStatus;
  final int? currentVehicleId;
  final String? manufacturer;
  final String? serialNumber;
  final String? lastCommunicationAt;

  const HardwareAsset({
    required this.id,
    required this.businessId,
    required this.model,
    required this.assetType,
    required this.operationalStatus,
    required this.installationStatus,
    this.connectionStatus = 'UNKNOWN',
    this.currentVehicleId,
    this.manufacturer,
    this.serialNumber,
    this.lastCommunicationAt,
  });

  factory HardwareAsset.fromJson(Map<String, dynamic> json) {
    return HardwareAsset(
      id: (json['id'] as num?)?.toInt() ?? 0,
      businessId: (json['business_id'] ?? json['device_name'] ?? 'ASSET').toString(),
      model: (json['model'] ?? json['device_name'] ?? 'GPS Tracker').toString(),
      assetType: (json['asset_type'] ?? 'TELEMATICS').toString(),
      operationalStatus: (json['operational_status'] ?? 'UNKNOWN').toString(),
      installationStatus: (json['installation_status'] ?? 'UNKNOWN').toString(),
      connectionStatus: (json['connection_status'] ?? 'UNKNOWN').toString(),
      currentVehicleId: (json['current_vehicle_id'] as num?)?.toInt(),
      manufacturer: json['manufacturer']?.toString(),
      serialNumber: (json['serial_number'] ?? json['imei'])?.toString(),
      lastCommunicationAt: json['last_communication_at']?.toString(),
    );
  }
}

class FleetRepository {
  final Dio _dio;
  final OfflineCacheService _cache;

  FleetRepository(this._dio, this._cache);

  Future<DriverInvite> createDriverInvite({
    int? vehicleId,
    int maxUses = 1,
    int expiresInHours = 24,
  }) async {
    try {
      final response = await _dio.post(
        '/api/v1/drivers/invites',
        data: {
          if (vehicleId != null) 'vehicle_id': vehicleId,
          'max_uses': maxUses,
          'expires_in_hours': expiresInHours,
        },
      );
      return DriverInvite.fromJson(
        Map<String, dynamic>.from(response.data as Map),
      );
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<List<DriverInvite>> listDriverInvites() async {
    try {
      final response = await _dio.get('/api/v1/drivers/invites');
      final raw = response.data is List ? response.data as List : const [];
      return raw
          .whereType<Map>()
          .map((e) => DriverInvite.fromJson(Map<String, dynamic>.from(e)))
          .toList();
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<void> revokeDriverInvite(String inviteId) async {
    try {
      await _dio.delete('/api/v1/drivers/invites/$inviteId');
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<String> generateInviteQR(
    String label, {
    int maxUses = 1,
    int expiresInDays = 7,
  }) async {
    try {
      final response = await _dio.post(
        '/api/v1/fleet/invite',
        data: {
          'label': label,
          'max_uses': maxUses,
          'expires_in_days': expiresInDays,
        },
      );
      return response.data['qr_data'].toString();
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<Map<String, dynamic>> uploadRCForOCR(String filePath) async {
    try {
      final formData = FormData.fromMap({
        'file': await MultipartFile.fromFile(filePath),
      });
      final response = await _dio.post('/api/v1/documents/ocr/rc', data: formData);
      final root = response.data is Map
          ? Map<String, dynamic>.from(response.data as Map)
          : <String, dynamic>{};
      final rawData = root['data'] is Map
          ? Map<String, dynamic>.from(root['data'] as Map)
          : <String, dynamic>{};
      if (root['upload_id'] != null) {
        rawData['upload_id'] = root['upload_id'];
      }
      if (root['preview_url'] != null) {
        rawData['preview_url'] = root['preview_url'];
      }
      return rawData;
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<Map<String, dynamic>> uploadLicenseForOCR(String filePath) async {
    try {
      final formData = FormData.fromMap({
        'file': await MultipartFile.fromFile(filePath),
      });
      final response =
          await _dio.post('/api/v1/documents/ocr/license', data: formData);
      final root = response.data is Map
          ? Map<String, dynamic>.from(response.data as Map)
          : <String, dynamic>{};
      final rawData = root['data'] is Map
          ? Map<String, dynamic>.from(root['data'] as Map)
          : <String, dynamic>{};
      if (root['upload_id'] != null) {
        rawData['upload_id'] = root['upload_id'];
      }
      if (root['preview_url'] != null) {
        rawData['preview_url'] = root['preview_url'];
      }
      return rawData;
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<List<Vehicle>> getVehicles({String? search, String? status}) async {
    final companyId = await SecureStorage.getCompanyId();
    try {
      final queryParameters = <String, dynamic>{'limit': 100};
      if (search != null && search.trim().isNotEmpty) {
        queryParameters['search'] = search.trim();
      }
      if (status != null && status != 'ALL') {
        queryParameters['status'] = status;
      }
      final response =
          await _dio.get('/api/v1/vehicles', queryParameters: queryParameters);
      final rawList = response.data is List ? response.data as List : const [];
      if (search == null || search.isEmpty) {
        await _cache.writeJson('vehicles_list', rawList, companyId: companyId);
      }
      return rawList
          .whereType<Map>()
          .map((x) => Vehicle.fromJson(Map<String, dynamic>.from(x)))
          .toList();
    } catch (e) {
      final apiErr = ApiException.fromDio(e);
      if (apiErr.isNetworkError) {
        final cached =
            await _cache.readJson('vehicles_list', companyId: companyId);
        if (cached != null && cached.data is List) {
          return (cached.data as List)
              .whereType<Map>()
              .map((x) => Vehicle.fromJson(Map<String, dynamic>.from(x)))
              .toList();
        }
      }
      throw apiErr;
    }
  }

  Future<Vehicle> addVehicle(Map<String, dynamic> data) async {
    try {
      final res = await _dio.post('/api/v1/vehicles', data: data);
      return Vehicle.fromJson(Map<String, dynamic>.from(res.data as Map));
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<Vehicle> updateVehicle(int id, Map<String, dynamic> data) async {
    try {
      final res = await _dio.patch('/api/v1/vehicles/$id', data: data);
      return Vehicle.fromJson(Map<String, dynamic>.from(res.data as Map));
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<void> deleteVehicle(int id) async {
    try {
      await _dio.delete('/api/v1/vehicles/$id');
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<Vehicle> assignDriverToVehicle(int vehicleId, int driverId) async {
    try {
      final res = await _dio.post(
        '/api/v1/vehicles/$vehicleId/assign-driver',
        queryParameters: {'driver_id': driverId},
      );
      return Vehicle.fromJson(Map<String, dynamic>.from(res.data as Map));
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<Vehicle> unassignDriverFromVehicle(int vehicleId) async {
    try {
      final res = await _dio.delete('/api/v1/vehicles/$vehicleId/unassign-driver');
      return Vehicle.fromJson(Map<String, dynamic>.from(res.data as Map));
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<List<Driver>> getDrivers() async {
    final companyId = await SecureStorage.getCompanyId();
    try {
      final response =
          await _dio.get('/api/v1/drivers', queryParameters: {'limit': 100});
      final rawList = response.data is List ? response.data as List : const [];
      await _cache.writeJson('drivers_list', rawList, companyId: companyId);
      return rawList
          .whereType<Map>()
          .map((x) => Driver.fromJson(Map<String, dynamic>.from(x)))
          .toList();
    } catch (e) {
      final apiErr = ApiException.fromDio(e);
      if (apiErr.isNetworkError) {
        final cached =
            await _cache.readJson('drivers_list', companyId: companyId);
        if (cached != null && cached.data is List) {
          return (cached.data as List)
              .whereType<Map>()
              .map((x) => Driver.fromJson(Map<String, dynamic>.from(x)))
              .toList();
        }
      }
      throw apiErr;
    }
  }

  Future<Driver> addDriver(Map<String, dynamic> data) async {
    try {
      final res = await _dio.post('/api/v1/drivers', data: data);
      return Driver.fromJson(Map<String, dynamic>.from(res.data as Map));
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<Driver> updateDriver(int driverId, Map<String, dynamic> data) async {
    try {
      final res = await _dio.patch('/api/v1/drivers/$driverId', data: data);
      return Driver.fromJson(Map<String, dynamic>.from(res.data as Map));
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<List<HardwareAsset>> getHardwareAssets() async {
    try {
      final response = await _dio.get('/api/v1/assets/hardware/devices');
      if (response.data is Map && response.data['devices'] is List) {
        return (response.data['devices'] as List)
            .whereType<Map>()
            .map((x) => HardwareAsset.fromJson(Map<String, dynamic>.from(x)))
            .toList();
      }
      final fallback = await _dio.get('/api/v1/assets');
      return (fallback.data as List)
          .whereType<Map>()
          .map((x) => HardwareAsset.fromJson(Map<String, dynamic>.from(x)))
          .toList();
    } catch (_) {
      try {
        final fallback = await _dio.get('/api/v1/assets');
        return (fallback.data as List)
            .whereType<Map>()
            .map((x) => HardwareAsset.fromJson(Map<String, dynamic>.from(x)))
            .toList();
      } catch (e) {
        throw ApiException.fromDio(e);
      }
    }
  }

  Future<Map<String, dynamic>> registerHardwareAsset(
    Map<String, dynamic> payload,
  ) async {
    try {
      final res = await _dio.post('/api/v1/assets/hardware', data: payload);
      return res.data is Map ? Map<String, dynamic>.from(res.data as Map) : {};
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<void> reassignHardwareAsset(int assetId, int? vehicleId) async {
    try {
      await _dio.post(
        '/api/v1/assets/hardware/devices/$assetId/reassign',
        data: {'vehicle_id': vehicleId, 'force': true},
      );
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<void> disconnectHardwareAsset(int assetId) async {
    try {
      await _dio.post('/api/v1/assets/hardware/devices/$assetId/disconnect');
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<Map<String, dynamic>> testHardwareConnection(int assetId) async {
    try {
      final res = await _dio
          .post('/api/v1/assets/hardware/devices/$assetId/test-connection');
      return Map<String, dynamic>.from(res.data as Map);
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<Map<String, dynamic>> getVehicleInsights(int vehicleId) async {
    try {
      final response =
          await _dio.get('/api/v1/owner/dashboard/vehicle/$vehicleId/insights');
      return Map<String, dynamic>.from(response.data as Map);
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<Map<String, dynamic>> getVehicleDetailBundle(int vehicleId) async {
    try {
      final results = await Future.wait([
        _safeGet('/api/v1/vehicles/$vehicleId'),
        _safeGet('/api/v1/owner/dashboard/vehicle/$vehicleId/insights'),
        _safeGet('/api/v1/vehicles/$vehicleId/trips'),
        _safeGet('/api/v1/vehicles/$vehicleId/expenses'),
        _safeGet('/api/v1/vehicles/$vehicleId/fuel'),
        _safeGet('/api/v1/vehicles/$vehicleId/maintenance'),
        _safeGet('/api/v1/documents', query: {'target_type': 'VEHICLE', 'target_id': '$vehicleId'}),
      ]);
      return {
        'vehicle': results[0],
        'insights': results[1],
        'trips': results[2] is List ? results[2] : const [],
        'expenses': results[3] is List ? results[3] : const [],
        'fuel': results[4] is List ? results[4] : const [],
        'maintenance': results[5] is List ? results[5] : const [],
        'documents': results[6] is List ? results[6] : const [],
      };
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<dynamic> _safeGet(String path, {Map<String, dynamic>? query}) async {
    try {
      final res = await _dio.get(path, queryParameters: query);
      return res.data;
    } catch (_) {
      return null;
    }
  }

  Future<Map<String, dynamic>> getDriverDetail(int driverId) async {
    try {
      final response = await _dio.get('/api/v1/drivers/$driverId');
      return Map<String, dynamic>.from(response.data as Map);
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<Map<String, dynamic>> getDriverBundle(int driverId) async {
    try {
      final results = await Future.wait([
        getDriverDetail(driverId),
        _safeGet('/api/v1/owner/dashboard/drivers/$driverId/documents'),
        _safeGet('/api/v1/drivers/$driverId/trips'),
        _safeGet('/api/v1/drivers/$driverId/expenses'),
        _safeGet('/api/v1/documents', query: {'target_type': 'DRIVER', 'target_id': '$driverId'}),
      ]);
      return {
        'driver': results[0],
        'kyc_docs': results[1],
        'trips': results[2] is List ? results[2] : const [],
        'expenses': results[3] is List ? results[3] : const [],
        'documents': results[4] is List ? results[4] : const [],
      };
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<Map<String, dynamic>> approveDriver(
    int driverId,
    String action, {
    String? reason,
  }) async {
    try {
      final response = await _dio.post(
        '/api/v1/drivers/$driverId/approve',
        data: {
          'action': action,
          if (reason != null && reason.isNotEmpty) 'reason': reason,
        },
      );
      return Map<String, dynamic>.from(response.data as Map);
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<Map<String, dynamic>> updateDriverStatus(
    int driverId,
    String status, {
    String? reason,
  }) async {
    try {
      final response = await _dio.post(
        '/api/v1/drivers/$driverId/status',
        data: {
          'status': status,
          if (reason != null && reason.isNotEmpty) 'reason': reason,
        },
      );
      return Map<String, dynamic>.from(response.data as Map);
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<List<Map<String, dynamic>>> listFleetTransfers() async {
    try {
      final response = await _dio.get('/api/v1/drivers/fleet-transfers');
      return response.data is List
          ? (response.data as List)
              .whereType<Map>()
              .map((e) => Map<String, dynamic>.from(e))
              .toList()
          : [];
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<void> decideFleetTransfer(
    int transferId,
    bool approve, {
    String? reason,
  }) async {
    try {
      final endpoint = approve
          ? '/api/v1/drivers/fleet-transfers/$transferId/approve'
          : '/api/v1/drivers/fleet-transfers/$transferId/reject';
      await _dio.post(
        endpoint,
        data: approve ? null : {'reason': reason ?? 'Rejected by company admin'},
      );
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<Map<String, dynamic>> verifyVehicleUlip(
    int vehicleId, {
    bool forceRefresh = true,
  }) async {
    try {
      final response = await _dio.post(
        '/api/v1/ulip/vehicles/$vehicleId/verify',
        data: {'force_refresh': forceRefresh},
      );
      return response.data is Map
          ? Map<String, dynamic>.from(response.data as Map)
          : {};
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<Map<String, dynamic>> verifyDriverUlip(
    int driverId, {
    required String dlNumber,
    required String dob,
    bool forceRefresh = true,
  }) async {
    try {
      final response = await _dio.post(
        '/api/v1/ulip/drivers/$driverId/verify',
        data: {
          'dl_number': dlNumber,
          'dob': dob,
          'force_refresh': forceRefresh,
        },
      );
      return response.data is Map
          ? Map<String, dynamic>.from(response.data as Map)
          : {};
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }
}
