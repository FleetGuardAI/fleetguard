import 'package:flutter/foundation.dart';

/// Centralized configuration for THE VAHAN Owner App.
/// No secrets are ever bundled in client code.
class AppConfig {
  AppConfig._();

  static const String appName = 'THE VAHAN';
  static const String appSubtitle = 'Owner Command Center';

  static const String _defaultProdApiUrl = 'https://fleetguard-hpip.onrender.com';

  static const String apiBaseUrl = String.fromEnvironment(
    'API_BASE_URL',
    defaultValue: _defaultProdApiUrl,
  );

  static String get normalizedApiBaseUrl {
    var trimmed = apiBaseUrl.trim().replaceAll(RegExp(r'/+$'), '');
    // Never point Flutter Web at Android-only loopback alias 10.0.2.2
    if (kIsWeb && trimmed.contains('10.0.2.2')) {
      debugPrint(
        '[AppConfig] 10.0.2.2 is Android-only; falling back to $_defaultProdApiUrl on Web.',
      );
      trimmed = _defaultProdApiUrl;
    }
    if (kReleaseMode) {
      final isLocal = trimmed.contains('127.0.0.1') ||
          trimmed.contains('localhost') ||
          trimmed.contains('10.0.2.2');
      if (isLocal || !trimmed.startsWith('https://')) {
        throw StateError(
          'CRITICAL: Release builds require an HTTPS production API_BASE_URL.',
        );
      }
    }
    return trimmed;
  }

  static String get wsBaseUrl {
    final base = normalizedApiBaseUrl;
    if (base.startsWith('https://')) {
      return base.replaceFirst('https://', 'wss://');
    }
    if (base.startsWith('http://')) {
      return base.replaceFirst('http://', 'ws://');
    }
    return 'wss://$base';
  }
}
