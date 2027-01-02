import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:fleetguard_driver/features/auth/data/auth_repository.dart';
import 'package:fleetguard_driver/features/auth/presentation/screens/driver_login_screen.dart';
import 'package:fleetguard_driver/features/auth/presentation/screens/fleet_mismatch_screen.dart';

class FakeAuthRepository extends AuthRepository {
  FakeAuthRepository({this.currentCompanyId, this.invites = const {}}) : super(Dio());

  final int? currentCompanyId;
  final Map<String, Map<String, dynamic>> invites;
  bool transferRequested = false;
  int? requestedTargetCompanyId;
  String? requestedInviteToken;

  @override
  Future<Map<String, dynamic>> resolveQr(String qrData, [String? phoneNumber]) async {
    final invite = invites[qrData];
    final targetCompanyId = invite?['company_id'];
    final targetCompanyName = invite?['company_name']?.toString();
    if (targetCompanyId is! int || targetCompanyId <= 0 || targetCompanyName == null || targetCompanyName.isEmpty) {
      return {'valid': false, 'action': 'INVALID', 'message': 'Invalid QR credential'};
    }

    final hasCurrentFleet = currentCompanyId != null && currentCompanyId! > 0;
    final isSameFleet = hasCurrentFleet && currentCompanyId == targetCompanyId;
    final isFleetMismatch = hasCurrentFleet && !isSameFleet;
    return {
      'valid': true,
      'action': isSameFleet
          ? 'LOGIN'
          : isFleetMismatch
          ? 'CONFIRM_SWITCH'
          : 'VERIFY_PHONE',
      'is_same_fleet': isSameFleet,
      'is_fleet_mismatch': isFleetMismatch,
      'current_company_id': currentCompanyId,
      'current_company_name': invite?['current_company_name'],
      'target_company_id': targetCompanyId,
      'target_company_name': targetCompanyName,
      'company_id': targetCompanyId,
      'company_name': targetCompanyName,
      'invite_token': qrData,
    };
  }

  @override
  Future<Map<String, dynamic>> requestFleetTransfer(String inviteToken, int targetCompanyId) async {
    transferRequested = true;
    requestedTargetCompanyId = targetCompanyId;
    requestedInviteToken = inviteToken;
    return {'id': 789, 'status': 'PENDING_APPROVAL', 'message': 'Fleet transfer request submitted successfully.'};
  }
}

void main() {
  setUpAll(() {
    GoogleFonts.config.allowRuntimeFetching = false;
  });
  group('Dual Login & Fleet Switch UI Tests', () {
    testWidgets('DriverLoginScreen renders both QR and Mobile login options', (tester) async {
      await tester.pumpWidget(const ProviderScope(child: MaterialApp(home: DriverLoginScreen())));

      // Verify title & branding
      expect(find.text('SC1 Driver'), findsOneWidget);
      expect(find.text('DRIVER PARTNER'), findsOneWidget);

      // Verify Dual Login Options
      expect(find.text('Login with QR Code'), findsOneWidget);
      expect(find.text('Login with Mobile Number'), findsOneWidget);

      // Verify Icons
      expect(find.byIcon(Icons.qr_code_scanner_rounded), findsOneWidget);
      expect(find.byIcon(Icons.phone_android_rounded), findsOneWidget);
    });

    testWidgets('FleetMismatchScreen renders comparative fleets and required disclosure', (tester) async {
      final fakeRepo = FakeAuthRepository();

      await tester.pumpWidget(
        ProviderScope(
          overrides: [authRepositoryProvider.overrideWithValue(fakeRepo)],
          child: const MaterialApp(
            home: FleetMismatchScreen(
              currentCompanyName: 'Fleet Alpha Logistics',
              targetCompanyName: 'Fleet Beta Express',
              targetCompanyId: 202,
              inviteToken: 'test_invite_token_b',
            ),
          ),
        ),
      );

      // Verify header
      expect(find.text('Switching Fleet Assignment'), findsOneWidget);

      // Verify Current Fleet and New Fleet
      expect(find.text('Fleet Alpha Logistics'), findsOneWidget);
      expect(find.text('Fleet Beta Express'), findsOneWidget);
      expect(find.text('CURRENT FLEET'), findsOneWidget);
      expect(find.text('NEW FLEET (SCANNED)'), findsOneWidget);

      // Verify Required Disclosure Text
      expect(
        find.text(
          'You are switching to a new fleet. Your current fleet assignment will be replaced only after the new registration and approval process is completed.',
        ),
        findsOneWidget,
      );

      // Verify Action Buttons
      expect(find.text('Continue Registration'), findsOneWidget);
      expect(find.text('Cancel & Stay in Current Fleet'), findsOneWidget);
    });

    test('FakeAuthRepository correctly resolves same fleet and mismatched fleet', () async {
      const currentCompanyId = 57;
      const targetCompanyId = 93;
      final repo = FakeAuthRepository(
        currentCompanyId: currentCompanyId,
        invites: {
          'same_fleet': {
            'company_id': currentCompanyId,
            'company_name': 'Fleet Alpha Logistics',
            'current_company_name': 'Fleet Alpha Logistics',
          },
          'mismatch': {
            'company_id': targetCompanyId,
            'company_name': 'Fleet Beta Express',
            'current_company_name': 'Fleet Alpha Logistics',
          },
        },
      );

      final sameFleetRes = await repo.resolveQr('same_fleet');
      expect(sameFleetRes['valid'], true);
      expect(sameFleetRes['action'], 'LOGIN');
      expect(sameFleetRes['is_same_fleet'], true);
      expect(sameFleetRes['is_fleet_mismatch'], false);
      expect(sameFleetRes['current_company_id'], currentCompanyId);
      expect(sameFleetRes['target_company_id'], currentCompanyId);

      final mismatchRes = await repo.resolveQr('mismatch');
      expect(mismatchRes['valid'], true);
      expect(mismatchRes['action'], 'CONFIRM_SWITCH');
      expect(mismatchRes['is_fleet_mismatch'], true);
      expect(mismatchRes['is_same_fleet'], false);
      expect(mismatchRes['current_company_id'], currentCompanyId);
      expect(mismatchRes['target_company_id'], targetCompanyId);

      final unauthenticatedRepo = FakeAuthRepository(
        invites: {
          'mismatch': {'company_id': targetCompanyId, 'company_name': 'Fleet Beta Express'},
        },
      );
      final unauthenticatedRes = await unauthenticatedRepo.resolveQr('mismatch');
      expect(unauthenticatedRes['valid'], true);
      expect(unauthenticatedRes['action'], 'VERIFY_PHONE');
      expect(unauthenticatedRes['is_same_fleet'], false);
      expect(unauthenticatedRes['is_fleet_mismatch'], false);

      for (final missingCompanyId in [null, 0, '']) {
        final missingIdentityRes = await FakeAuthRepository(
          currentCompanyId: currentCompanyId,
          invites: {
            'missing_identity': {'company_id': missingCompanyId, 'company_name': 'Fleet Without Identity'},
          },
        ).resolveQr('missing_identity');
        expect(missingIdentityRes['valid'], false);
        expect(missingIdentityRes['action'], 'INVALID');
      }

      final emptyCurrentFleetRes = await FakeAuthRepository(
        currentCompanyId: 0,
        invites: {
          'mismatch': {'company_id': targetCompanyId, 'company_name': 'Fleet Beta Express'},
        },
      ).resolveQr('mismatch');
      expect(emptyCurrentFleetRes['action'], 'VERIFY_PHONE');
      expect(emptyCurrentFleetRes['is_same_fleet'], false);
      expect(emptyCurrentFleetRes['is_fleet_mismatch'], false);
    });
  });
}
