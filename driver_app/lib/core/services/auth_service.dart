import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../utils/logger.dart';
import '../storage/secure_storage.dart';
import '../storage/local_database.dart';
import '../network/api_client.dart';
import '../routing/app_router.dart';
import '../../features/trip/data/tracking_service.dart';
import '../../features/auth/data/auth_repository.dart';
import 'location_service.dart';
import 'websocket_service.dart';

final authServiceProvider = Provider<AuthService>((ref) {
  return AuthService(ref);
});

class AuthService extends ChangeNotifier {
  AuthService(this._ref);
  final Ref _ref;

  Future<bool> syncProfile() async {
    try {
      final authRepo = _ref.read(authRepositoryProvider);
      final profile = await authRepo.getProfile();
      var changed = false;

      final vStatus = profile['verification_status']?.toString();
      if (vStatus != null && vStatus.isNotEmpty) {
        final current = await SecureStorage.getVerificationStatus();
        if (current != vStatus) {
          await SecureStorage.setVerificationStatus(vStatus);
          changed = true;
        }
      }

      final dStatus = profile['status']?.toString();
      if (dStatus != null && dStatus.isNotEmpty) {
        final currentD = await SecureStorage.getDriverStatus();
        if (currentD != dStatus) {
          await SecureStorage.setDriverStatus(dStatus);
          changed = true;
        }
      }

      if (profile['name'] != null && profile['name'].toString().isNotEmpty) {
        await SecureStorage.setDriverName(profile['name'].toString());
      }
      if (profile['company_name'] != null && profile['company_name'].toString().isNotEmpty) {
        await SecureStorage.setCompanyName(profile['company_name'].toString());
      }

      if (changed) notifyListeners();
      return true;
    } catch (e) {
      AppLogger.error('Sync profile failed', e);
      return false;
    }
  }

  void triggerStateUpdate() {
    notifyListeners();
  }

  Future<void> logout() async {
    try {
      final token = await SecureStorage.getAccessToken();
      if (token != null && token.isNotEmpty) {
        await _ref.read(apiClientProvider).post('/api/v1/auth/logout');
      }
    } catch (_) {}

    try {
      _ref.read(trackingServiceProvider).stopTracking();
    } catch (_) {}

    try {
      await LocationService.stopTracking();
    } catch (_) {}

    try {
      await _ref.read(webSocketServiceProvider).disconnect();
    } catch (_) {}

    try {
      await LocalDatabase.clearAll();
    } catch (_) {}

    await SecureStorage.clearAll();
    _ref.invalidate(trackingServiceProvider);

    try {
      _ref.read(appRouterProvider).go('/auth/login');
    } catch (_) {}

    notifyListeners();
  }
}
