import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter_jailbreak_detection_plus/flutter_jailbreak_detection_plus.dart';
import '../utils/logger.dart';

/// Root/Jailbreak detection for security hardening
class RootDetection {
  /// Check if device is rooted (Android) or jailbroken (iOS)
  static Future<bool> isDeviceRooted() async {
    if (kIsWeb) return false;
    try {
      final bool jailbroken = await FlutterJailbreakDetectionPlus.jailbroken;
      final bool developerMode = await FlutterJailbreakDetectionPlus.developerMode;
      
      if (jailbroken || developerMode) {
        AppLogger.warning('SECURITY RISK: Root/Jailbreak or Developer Mode detected!');
        return true;
      }
      
      AppLogger.info('Root detection check completed: SAFE');
      return false;
    } catch (e) {
      AppLogger.error('Root detection failed: $e');
      return false;
    }
  }
}
