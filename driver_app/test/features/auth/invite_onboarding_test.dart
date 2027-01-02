import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';

import 'package:fleetguard_driver/features/auth/data/auth_repository.dart';
import 'package:fleetguard_driver/features/auth/presentation/screens/driver_login_screen.dart';
import 'package:fleetguard_driver/features/auth/presentation/screens/qr_scan_screen.dart';

class _FakeInviteAuthRepository extends AuthRepository {
  _FakeInviteAuthRepository() : super(Dio());

  String? lastValidatedCode;

  @override
  Future<Map<String, dynamic>> validateDriverInviteCode(String rawCode) async {
    final cleaned = AuthRepository.extractInviteCode(rawCode);
    lastValidatedCode = cleaned;
    return {
      'valid': true,
      'invite_code': cleaned,
      'org_name': 'Shree Balaji Logistics',
      'expires_at': DateTime.now().toUtc().add(const Duration(hours: 24)).toIso8601String(),
    };
  }
}

void main() {
  setUpAll(() {
    GoogleFonts.config.allowRuntimeFetching = false;
  });

  group('Driver Invite Onboarding UI', () {
    testWidgets('DriverLoginScreen renders Join a Fleet entry point', (tester) async {
      await tester.pumpWidget(
        const ProviderScope(
          child: MaterialApp(home: DriverLoginScreen()),
        ),
      );

      expect(find.text('Join a Fleet'), findsOneWidget);
      expect(find.text('Login with QR Code'), findsOneWidget);
      expect(find.text('Login with Mobile Number'), findsOneWidget);
    });

    testWidgets('QrScanScreen supports 8-char code entry and displays fleet confirmation',
        (tester) async {
      const storageChannel = MethodChannel('plugins.it_nomads.com/flutter_secure_storage');
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(storageChannel, (call) async => null);
      addTearDown(() {
        TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
            .setMockMethodCallHandler(storageChannel, null);
      });

      final repo = _FakeInviteAuthRepository();

      await tester.pumpWidget(
        ProviderScope(
          overrides: [authRepositoryProvider.overrideWithValue(repo)],
          child: const MaterialApp(
            home: QrScanScreen(requestCameraPermissionOnInit: false),
          ),
        ),
      );
      await tester.pumpAndSettle();

      // Permission denied fallback shows Enter 8-Char Code Instead
      expect(find.text('Enter 8-Char Code Instead'), findsOneWidget);
      await tester.tap(find.text('Enter 8-Char Code Instead'));
      await tester.pumpAndSettle();

      await tester.enterText(
        find.byKey(const Key('driver_invite_code_input')),
        'vahan824',
      );
      await tester.tap(find.byKey(const Key('driver_verify_invite_code_button')));
      await tester.pumpAndSettle();

      expect(repo.lastValidatedCode, 'VAHAN824');
      expect(find.text('Shree Balaji Logistics'), findsOneWidget);
      expect(find.text('Continue to Mobile OTP'), findsOneWidget);
    });
  });
}
