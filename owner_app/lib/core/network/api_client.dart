import 'dart:async';
import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../config/app_config.dart';
import '../router/app_router.dart';
import '../storage/offline_cache_service.dart';
import '../storage/secure_storage.dart';

final apiClientProvider = Provider<ApiClient>((ref) {
  return ApiClient(ref);
});

/// Structured API exception surfaced cleanly to repositories and UI screens.
class ApiException implements Exception {
  final int? statusCode;
  final String message;
  final bool isNetworkError;
  final bool isAuthError;
  final bool isForbidden;

  const ApiException({
    this.statusCode,
    required this.message,
    this.isNetworkError = false,
    this.isAuthError = false,
    this.isForbidden = false,
  });

  factory ApiException.fromDio(Object error) {
    if (error is ApiException) return error;
    if (error is DioException) {
      if (error.error is ApiException) {
        return error.error as ApiException;
      }
      final code = error.response?.statusCode;
      final isNet = error.type == DioExceptionType.connectionError ||
          error.type == DioExceptionType.connectionTimeout ||
          error.type == DioExceptionType.receiveTimeout ||
          error.type == DioExceptionType.sendTimeout;

      if (kDebugMode) {
        debugPrint(
          '[ApiException] ${error.requestOptions.method} ${error.requestOptions.uri} '
          '| type=${error.type} | status=$code | msg=${error.message} | data=${error.response?.data}',
        );
      }

      String msg = 'Request failed';
      final data = error.response?.data;
      if (data is Map) {
        final detail = data['detail'] ?? data['message'] ?? data['error'];
        if (detail is String && detail.trim().isNotEmpty) {
          msg = detail.trim();
        } else if (detail is List && detail.isNotEmpty) {
          msg = detail
              .map((item) => item is Map ? (item['msg'] ?? item.toString()) : item.toString())
              .join(', ');
        }
      } else if (isNet) {
        msg = kIsWeb
            ? 'Network unavailable (check connection or CORS headers for ${error.requestOptions.baseUrl}).'
            : 'Network unavailable. Check internet connection and retry.';
      } else if (error.message != null && error.message!.trim().isNotEmpty) {
        msg = error.message!.trim();
      }

      return ApiException(
        statusCode: code,
        message: msg,
        isNetworkError: isNet,
        isAuthError: code == 401,
        isForbidden: code == 403,
      );
    }
    return ApiException(message: error.toString());
  }

  @override
  String toString() => message;
}

class ApiClient {
  late final Dio dio;
  final Ref ref;

  String get baseUrl => AppConfig.normalizedApiBaseUrl;

  ApiClient(this.ref) {
    dio = Dio(
      BaseOptions(
        baseUrl: baseUrl,
        connectTimeout: const Duration(seconds: 30),
        receiveTimeout: const Duration(seconds: 45),
        sendTimeout: const Duration(seconds: 45),
        headers: const {
          'Content-Type': 'application/json',
          'Accept': 'application/json',
        },
      ),
    );
    if (kDebugMode) {
      dio.interceptors.add(
        LogInterceptor(
          requestHeader: false,
          responseHeader: false,
          requestBody: false,
          responseBody: false,
        ),
      );
    }
    dio.interceptors.add(_AuthInterceptor(ref, dio));
  }

  /// Replay queued safe offline actions once network connectivity resumes.
  Future<int> flushPendingActions() async {
    final cache = ref.read(offlineCacheServiceProvider);
    final pending = await cache.getPendingActions();
    ref.read(pendingSyncCountProvider.notifier).state = pending.length;
    if (pending.isEmpty) return 0;

    int synced = 0;
    for (final action in pending) {
      try {
        await dio.request(
          action.endpoint,
          data: action.payload,
          options: Options(method: action.method),
        );
        await cache.removePendingAction(action.id);
        synced++;
      } catch (e) {
        final apiErr = ApiException.fromDio(e);
        if (apiErr.statusCode != null &&
            apiErr.statusCode! >= 400 &&
            apiErr.statusCode! < 500 &&
            apiErr.statusCode != 401 &&
            apiErr.statusCode != 429) {
          // Permanent validation/conflict error — drop broken queue item after recording
          await cache.removePendingAction(action.id);
        } else {
          await cache.updatePendingAction(
            action.copyWith(
              attempts: action.attempts + 1,
              lastError: apiErr.message,
            ),
          );
        }
      }
    }
    final remaining = await cache.getPendingActions();
    ref.read(pendingSyncCountProvider.notifier).state = remaining.length;
    return synced;
  }
}

class _AuthInterceptor extends Interceptor {
  final Ref ref;
  final Dio dio;
  Completer<String?>? _refreshCompleter;

  _AuthInterceptor(this.ref, this.dio);

  @override
  Future<void> onRequest(
    RequestOptions options,
    RequestInterceptorHandler handler,
  ) async {
    final token = await SecureStorage.getAccessToken();
    if (token != null && token.isNotEmpty) {
      options.headers['Authorization'] = 'Bearer $token';
    }
    handler.next(options);
  }

  @override
  void onResponse(Response response, ResponseInterceptorHandler handler) {
    if (ref.read(isOfflineModeProvider)) {
      ref.read(isOfflineModeProvider.notifier).state = false;
    }
    ref.read(lastSyncTimestampProvider.notifier).state = DateTime.now().toUtc();
    handler.next(response);
  }

  @override
  Future<void> onError(DioException err, ErrorInterceptorHandler handler) async {
    final isNet = err.type == DioExceptionType.connectionError ||
        err.type == DioExceptionType.connectionTimeout ||
        err.type == DioExceptionType.receiveTimeout ||
        err.type == DioExceptionType.sendTimeout;

    if (isNet) {
      ref.read(isOfflineModeProvider.notifier).state = true;
      // Single safe retry for idempotent GET requests on transient timeout
      final retries = (err.requestOptions.extra['_retryCount'] as int?) ?? 0;
      if (err.requestOptions.method.toUpperCase() == 'GET' && retries < 1) {
        await Future.delayed(const Duration(milliseconds: 600));
        final retryOpts = err.requestOptions;
        retryOpts.extra['_retryCount'] = retries + 1;
        try {
          final res = await dio.fetch(retryOpts);
          return handler.resolve(res);
        } catch (_) {}
      }
      return handler.next(err);
    }

    if (err.response?.statusCode == 401) {
      if (err.requestOptions.path.contains('/auth/refresh') ||
          err.requestOptions.path.contains('/auth/login') ||
          err.requestOptions.path.contains('/auth/verify-otp') ||
          err.requestOptions.path.contains('/auth/owner-qr/verify')) {
        return handler.next(err);
      }

      final newToken = await _obtainRefreshedToken(err.requestOptions.baseUrl);
      if (newToken == null || newToken.isEmpty) {
        await _logout();
        return handler.next(err);
      }

      // Multipart FormData streams cannot safely be replayed blindly
      final options = err.requestOptions;
      if (options.data is FormData) {
        return handler.next(err);
      }
      options.headers['Authorization'] = 'Bearer $newToken';
      try {
        final cloned = await dio.fetch(options);
        return handler.resolve(cloned);
      } catch (retryErr) {
        if (retryErr is DioException && retryErr.response?.statusCode == 401) {
          await _logout();
        }
        return handler.next(err);
      }
    }

    return handler.next(err);
  }

  Future<String?> _obtainRefreshedToken(String baseUrl) async {
    if (_refreshCompleter != null) {
      return _refreshCompleter!.future;
    }
    final completer = Completer<String?>();
    _refreshCompleter = completer;

    try {
      final refreshToken = await SecureStorage.getRefreshToken();
      if (refreshToken == null || refreshToken.isEmpty) {
        completer.complete(null);
        return null;
      }

      final refreshDio = Dio(
        BaseOptions(
          baseUrl: baseUrl.isNotEmpty ? baseUrl : AppConfig.normalizedApiBaseUrl,
          connectTimeout: const Duration(seconds: 20),
          receiveTimeout: const Duration(seconds: 20),
        ),
      );
      final response = await refreshDio.post(
        '/api/v1/auth/refresh',
        data: {'refresh_token': refreshToken},
      );

      final data = response.data as Map<String, dynamic>;
      final newAccess = data['access_token']?.toString();
      final newRefresh = data['refresh_token']?.toString();
      if (newAccess == null || newAccess.isEmpty) {
        completer.complete(null);
        return null;
      }
      await SecureStorage.setAccessToken(newAccess);
      if (newRefresh != null && newRefresh.isNotEmpty) {
        await SecureStorage.setRefreshToken(newRefresh);
      }
      completer.complete(newAccess);
      return newAccess;
    } catch (_) {
      completer.complete(null);
      return null;
    } finally {
      _refreshCompleter = null;
    }
  }

  Future<void> _logout() async {
    await SecureStorage.clearAuth();
    ref.read(authStateProvider.notifier).state = false;
  }
}
