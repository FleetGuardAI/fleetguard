import 'package:flutter/foundation.dart';

/// The Vahan Driver App Configuration
///
/// Central configuration constants loaded from compile-time `--dart-define` flags.
class AppConfig {
  AppConfig._();

  static const String appName = 'THE VAHAN Driver';
  static const String appVersion = '1.0.0';

  static const String _rawApiBaseUrl = String.fromEnvironment(
    'API_BASE_URL',
    defaultValue: 'https://fleetguard-hpip.onrender.com',
  );

  /// Backend API base URL with release transport safety validation
  static String get apiBaseUrl {
    final trimmed = _rawApiBaseUrl.trim().replaceFirst(RegExp(r'/+$'), '');
    if (kReleaseMode) {
      final isLocal = trimmed.contains('127.0.0.1') ||
          trimmed.contains('localhost') ||
          trimmed.contains('10.0.2.2');
      if (!trimmed.startsWith('https://') || isLocal) {
        throw StateError(
          'Production Driver App release builds require a non-local HTTPS API_BASE_URL.',
        );
      }
    }
    return trimmed;
  }

  /// WebSocket URL
  static String get wsBaseUrl {
    final uri = Uri.parse(apiBaseUrl);
    final scheme = uri.scheme == 'https' ? 'wss' : 'ws';
    return uri.hasPort
        ? '$scheme://${uri.host}:${uri.port}'
        : '$scheme://${uri.host}';
  }

  /// API version prefix
  static const String apiPrefix = '/api/v1';

  /// Driver app API prefix
  static const String driverApiPrefix = '/api/v1/driver-app';


  /// GPS tracking interval in seconds
  static const int gpsIntervalSeconds = 5;

  /// GPS batch upload size
  static const int gpsBatchSize = 20;

  /// Location sync interval in seconds
  static const int locationSyncIntervalSeconds = 30;

  /// WebSocket reconnect delay in seconds
  static const int wsReconnectDelaySec = 3;

  /// Maximum offline queue size
  static const int maxOfflineQueueSize = 1000;

  /// Image compression quality (0-100)
  static const int imageCompressionQuality = 75;

  /// Maximum image dimension in pixels
  static const int maxImageDimension = 1920;

  /// Token refresh threshold in minutes
  static const int tokenRefreshThresholdMinutes = 5;
}
