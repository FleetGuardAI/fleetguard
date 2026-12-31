import 'dart:typed_data';
import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../core/network/api_client.dart';
import '../../../core/storage/offline_cache_service.dart';
import '../../../core/storage/secure_storage.dart';
import '../models/today_feed_models.dart';

final todayRepositoryProvider = Provider<TodayRepository>((ref) {
  final apiClient = ref.watch(apiClientProvider);
  final cache = ref.watch(offlineCacheServiceProvider);
  return TodayRepository(apiClient.dio, cache);
});

class TodayRepository {
  final Dio _dio;
  final OfflineCacheService _cache;

  TodayRepository(this._dio, this._cache);

  Future<TodayFeedData> getTodayFeed() async {
    final companyId = await SecureStorage.getCompanyId();
    try {
      final response = await _dio.get('/api/v1/owner/today-feed');
      final map = response.data is Map
          ? Map<String, dynamic>.from(response.data as Map)
          : <String, dynamic>{};
      await _cache.writeJson('owner_today_feed', map, companyId: companyId);
      return TodayFeedData.fromJson(map);
    } catch (e) {
      final apiErr = ApiException.fromDio(e);
      if (apiErr.isNetworkError) {
        final cached =
            await _cache.readJson('owner_today_feed', companyId: companyId);
        if (cached != null && cached.data is Map) {
          return TodayFeedData.fromJson(
            Map<String, dynamic>.from(cached.data as Map),
            isFromCache: true,
          );
        }
      }
      throw apiErr;
    }
  }

  Future<Map<String, dynamic>> resolveApproval({
    required String approvalId,
    required String decision,
  }) async {
    try {
      final response = await _dio.post(
        '/api/v1/owner/approvals/$approvalId/resolve',
        data: {'decision': decision},
      );
      return response.data is Map
          ? Map<String, dynamic>.from(response.data as Map)
          : <String, dynamic>{'status': 'ok'};
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<Uint8List> fetchMorningBriefingAudioBytes({
    String lang = 'hinglish',
  }) async {
    try {
      final response = await _dio.get<List<int>>(
        '/api/v1/copilot/morning-briefing/audio',
        queryParameters: {'lang': lang},
        options: Options(responseType: ResponseType.bytes),
      );
      final raw = response.data;
      if (raw == null || raw.isEmpty) {
        throw const ApiException(message: 'Empty morning briefing audio');
      }
      return Uint8List.fromList(raw);
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<Map<String, dynamic>?> getMorningBriefingDetails() async {
    try {
      final response = await _dio.get('/api/v1/copilot/morning-briefing');
      return response.data is Map
          ? Map<String, dynamic>.from(response.data as Map)
          : null;
    } catch (_) {
      return null;
    }
  }

  Future<Map<String, dynamic>> renewVehicleCompliance({
    required int vehicleId,
    required String docType,
    required String newExpiryDate,
    String? stagedUploadId,
  }) async {
    try {
      final response = await _dio.post(
        '/api/v1/vehicles/$vehicleId/compliance/renew',
        data: {
          'doc_type': docType,
          'new_expiry_date': newExpiryDate,
          if (stagedUploadId != null && stagedUploadId.isNotEmpty)
            'staged_upload_id': stagedUploadId,
        },
      );
      return response.data is Map
          ? Map<String, dynamic>.from(response.data as Map)
          : <String, dynamic>{'status': 'ok'};
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<Map<String, dynamic>> snoozeComplianceAlert({
    required String alertId,
    int days = 3,
  }) async {
    final cleanId = alertId.startsWith('compliance:')
        ? alertId.substring('compliance:'.length)
        : alertId;
    try {
      final response = await _dio.post(
        '/api/v1/compliance-alerts/$cleanId/snooze',
        data: {'days': days},
      );
      return response.data is Map
          ? Map<String, dynamic>.from(response.data as Map)
          : <String, dynamic>{'status': 'ok'};
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }

  Future<Map<String, dynamic>> stageComplianceDocument({
    required String filePath,
    required String docCategory,
  }) async {
    try {
      final formData = FormData.fromMap({
        'file': await MultipartFile.fromFile(filePath),
        'doc_category': docCategory,
      });
      final response = await _dio.post('/api/v1/documents/stage', data: formData);
      return response.data is Map
          ? Map<String, dynamic>.from(response.data as Map)
          : <String, dynamic>{};
    } catch (e) {
      throw ApiException.fromDio(e);
    }
  }
}
