import 'package:flutter_test/flutter_test.dart';
import 'package:fleetguard_driver/core/config/app_config.dart';
import 'package:fleetguard_driver/core/network/api_endpoints.dart';

void main() {
  group('AppConfig & Auth Endpoints', () {
    test('wsBaseUrl builds valid wss URL without :0 port bug', () {
      expect(AppConfig.apiBaseUrl.startsWith('https://'), isTrue);
      expect(AppConfig.wsBaseUrl.startsWith('wss://'), isTrue);
      expect(AppConfig.wsBaseUrl.contains(':0'), isFalse);
    });

    test('Auth endpoints match backend FastAPI contract', () {
      expect(ApiEndpoints.sendOtp, '/api/v1/driver-app/send-otp');
      expect(ApiEndpoints.resendOtp, '/api/v1/driver-app/resend-otp');
      expect(ApiEndpoints.verifyOtp, '/api/v1/driver-app/verify-otp');
      expect(ApiEndpoints.refreshToken, '/api/v1/driver-app/refresh-token');
    });
  });
}
