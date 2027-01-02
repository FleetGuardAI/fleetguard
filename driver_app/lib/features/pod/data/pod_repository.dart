import 'dart:convert';
import 'dart:io';
import 'package:connectivity_plus/connectivity_plus.dart';
import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../../core/network/api_client.dart';
import '../../../../core/network/api_endpoints.dart';
import '../../../models/offline_record.dart';
import '../../../services/sync_service.dart';

final podRepositoryProvider = Provider<PodRepository>((ref) {
  final apiClient = ref.watch(apiClientProvider);
  return PodRepository(apiClient.dio);
});

class PodRepository {
  PodRepository(this._dio);
  final Dio _dio;

  Future<String> uploadFile(File file, String documentType, {int? tripId}) async {
    try {
      final formMap = <String, dynamic>{
        'document_type': documentType,
        'file': await MultipartFile.fromFile(file.path),
      };
      if (tripId != null) {
        formMap['trip_id'] = tripId.toString();
      }
      final formData = FormData.fromMap(formMap);

      final response = await _dio.post(
        ApiEndpoints.uploadDocument,
        data: formData,
        options: Options(
          receiveTimeout: const Duration(seconds: 60),
          sendTimeout: const Duration(seconds: 60),
        ),
      );
      return (response.data['raw_path'] ?? response.data['url'] ?? response.data['storage_path'] ?? '').toString();
    } catch (e) {
      throw Exception('Failed to upload $documentType: $e');
    }
  }

  Future<void> _saveOffline({
    required int tripId,
    required String receiverName,
    required String remarks,
    required File signatureFile,
    File? photoFile,
  }) async {
    final signatureBytes = await signatureFile.readAsBytes();
    final signatureBase64 = base64Encode(signatureBytes);

    String photoBase64 = '';
    if (photoFile != null) {
      final photoBytes = await photoFile.readAsBytes();
      photoBase64 = base64Encode(photoBytes);
    }

    if (kIsWeb) {
      throw Exception('Offline POD queuing is unavailable on web.');
    }
    final syncService = await SyncService.init();
    final pod = OfflinePOD(
      tripId: tripId.toString(),
      base64Image: photoBase64,
      signatureBase64: signatureBase64,
      receiverName: receiverName,
      notes: remarks,
      isSynced: false,
      createdAt: DateTime.now(),
    );
    await syncService.savePod(pod);
  }

  Future<void> submitPod({
    required int tripId,
    required String receiverName,
    required String remarks,
    required File signatureFile,
    File? photoFile,
  }) async {
    final connectivityResults = await Connectivity().checkConnectivity();
    final isOffline = connectivityResults.isEmpty ||
        (connectivityResults.length == 1 && connectivityResults.contains(ConnectivityResult.none));

    if (isOffline) {
      await _saveOffline(
        tripId: tripId,
        receiverName: receiverName,
        remarks: remarks,
        signatureFile: signatureFile,
        photoFile: photoFile,
      );
      return;
    }

    try {
      final signatureUrl = await uploadFile(signatureFile, 'signature', tripId: tripId);
      String? photoUrl;
      if (photoFile != null) {
        photoUrl = await uploadFile(photoFile, 'pod_photo', tripId: tripId);
      }

      await _dio.post(
        ApiEndpoints.pod(tripId),
        data: {
          'signature_url': signatureUrl,
          'photos': photoUrl != null ? [photoUrl] : [],
          'remarks': remarks,
          'receiver_name': receiverName,
        },
        options: Options(
          receiveTimeout: const Duration(seconds: 60),
          sendTimeout: const Duration(seconds: 60),
        ),
      );
    } on DioException catch (e) {
      if (e.type == DioExceptionType.connectionError ||
          e.type == DioExceptionType.connectionTimeout ||
          e.type == DioExceptionType.receiveTimeout) {
        await _saveOffline(
          tripId: tripId,
          receiverName: receiverName,
          remarks: remarks,
          signatureFile: signatureFile,
          photoFile: photoFile,
        );
        return;
      }
      throw Exception('Failed to submit POD: ${e.message}');
    } catch (e) {
      throw Exception('Failed to submit POD: $e');
    }
  }
}
