import 'dart:convert';
import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../../core/network/api_client.dart';

final ownerDocumentsRepositoryProvider = Provider<OwnerDocumentsRepository>((ref) {
  final apiClient = ref.watch(apiClientProvider);
  return OwnerDocumentsRepository(apiClient.dio);
});

class OwnerDocumentsRepository {
  final Dio _dio;

  OwnerDocumentsRepository(this._dio);

  Future<Map<String, dynamic>> getExpirySummary() async {
    final response = await _dio.get('/api/v1/documents/expiry/summary');
    return Map<String, dynamic>.from(response.data);
  }

  Future<List<Map<String, dynamic>>> listDocuments({String? expiryStatus, String? verificationStatus}) async {
    final query = <String, dynamic>{};
    if (expiryStatus != null && expiryStatus.isNotEmpty && expiryStatus != 'ALL') {
      query['expiry_status'] = expiryStatus;
    }
    if (verificationStatus != null && verificationStatus.isNotEmpty && verificationStatus != 'ALL') {
      query['verification_status'] = verificationStatus;
    }
    final response = await _dio.get('/api/v1/documents', queryParameters: query);
    return List<Map<String, dynamic>>.from(response.data);
  }

  Future<Map<String, dynamic>> uploadDocument({
    required String filePath,
    required String name,
    required String category,
    required String targetType,
    required String targetId,
    String? expiryDate,
    bool isNonExpiring = false,
    String? nonExpiringJustification,
    String? documentNumber,
  }) async {
    try {
      final formMap = <String, dynamic>{
        'name': name,
        'category': category,
        'target_type': targetType,
        'target_id': targetId,
        'is_non_expiring': isNonExpiring ? 'true' : 'false',
        'file': await MultipartFile.fromFile(
          filePath,
          filename: filePath.split(RegExp(r'[/\\]')).last,
        ),
        'document_metadata': jsonEncode({}),
      };
      if (expiryDate != null && expiryDate.isNotEmpty) {
        formMap['expiry_date'] = expiryDate;
      }
      if (nonExpiringJustification != null && nonExpiringJustification.isNotEmpty) {
        formMap['non_expiring_justification'] = nonExpiringJustification;
      }
      if (documentNumber != null && documentNumber.isNotEmpty) {
        formMap['document_number'] = documentNumber;
      }

      final response = await _dio.post(
        '/api/v1/documents',
        data: FormData.fromMap(formMap),
      );
      return Map<String, dynamic>.from(response.data);
    } on DioException catch (e) {
      final detail = e.response?.data is Map ? e.response?.data['detail'] : e.message;
      throw Exception('Failed to upload document: $detail');
    }
  }

  Future<Map<String, dynamic>> updateDocumentExpiry(
    String documentId, {
    String? expiryDate,
    bool? isNonExpiring,
    String? nonExpiringJustification,
    String? documentNumber,
  }) async {
    try {
      final response = await _dio.patch(
        '/api/v1/documents/$documentId',
        data: {
          if (expiryDate != null && expiryDate.isNotEmpty) 'expiry_date': expiryDate,
          if (isNonExpiring != null) 'is_non_expiring': isNonExpiring,
          if (nonExpiringJustification != null && nonExpiringJustification.isNotEmpty)
            'non_expiring_justification': nonExpiringJustification,
          if (documentNumber != null && documentNumber.isNotEmpty) 'document_number': documentNumber,
        },
      );
      return Map<String, dynamic>.from(response.data);
    } on DioException catch (e) {
      final detail = e.response?.data is Map ? e.response?.data['detail'] : e.message;
      throw Exception('Failed to update expiry: $detail');
    }
  }

  Future<Map<String, dynamic>> verifyDocument(
    String documentId, {
    required String status,
    String? rejectionReason,
  }) async {
    try {
      final response = await _dio.post(
        '/api/v1/documents/$documentId/verify',
        data: {
          'status': status,
          if (rejectionReason != null && rejectionReason.trim().isNotEmpty)
            'rejection_reason': rejectionReason.trim(),
        },
      );
      return Map<String, dynamic>.from(response.data);
    } on DioException catch (e) {
      final detail = e.response?.data is Map ? e.response?.data['detail'] : e.message;
      throw Exception('Failed to verify document: $detail');
    }
  }

  Future<Map<String, dynamic>> sweepExpiry() async {
    final response = await _dio.post('/api/v1/documents/expiry/sweep');
    return Map<String, dynamic>.from(response.data);
  }
}
