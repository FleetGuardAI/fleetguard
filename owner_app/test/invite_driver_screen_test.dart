import 'package:dio/dio.dart';
import 'package:fleetguard_owner/core/storage/offline_cache_service.dart';
import 'package:fleetguard_owner/core/theme/app_theme.dart';
import 'package:fleetguard_owner/features/fleet/data/fleet_repository.dart';
import 'package:fleetguard_owner/features/fleet/presentation/screens/add_driver_screen.dart';
import 'package:fleetguard_owner/features/fleet/presentation/screens/invite_driver_screen.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:qr_flutter/qr_flutter.dart';

class _FakeInviteFleetRepository extends FleetRepository {
  int createCalls = 0;
  int revokeCalls = 0;
  int? lastVehicleId;
  final List<Vehicle> vehicles;

  _FakeInviteFleetRepository({this.vehicles = const []})
      : super(Dio(), OfflineCacheService());

  @override
  Future<List<Vehicle>> getVehicles({String? search, String? status}) async =>
      vehicles;

  @override
  Future<DriverInvite> createDriverInvite({
    int? vehicleId,
    int maxUses = 1,
    int expiresInHours = 24,
  }) async {
    createCalls += 1;
    lastVehicleId = vehicleId;
    final code = createCalls == 1 ? 'VAHAN824' : 'VAHAN999';
    return DriverInvite(
      inviteId: '11111111-1111-1111-1111-11111111111$createCalls',
      inviteCode: code,
      qrPayload: 'fleetguard://join?code=$code',
      shareUrl: 'https://thevahan.app/join?code=$code',
      whatsappText: 'Namaste! Join fleet with code $code',
      vehicleId: vehicleId,
      vehicleRegistration: vehicleId == 10 ? 'HR55 AB 1422' : null,
      maxUses: maxUses,
      usesCount: 0,
      expiresAt: DateTime.now().toUtc().add(const Duration(hours: 24)),
      createdAt: DateTime.now().toUtc(),
    );
  }

  @override
  Future<void> revokeDriverInvite(String inviteId) async {
    revokeCalls += 1;
  }
}

void main() {
  group('InviteDriverScreen replaces manual Add Driver form', () {
    testWidgets(
        'renders QR code, 8-char invite code, WhatsApp share, copy CTA, and vehicle selector',
        (WidgetTester tester) async {
      tester.view.physicalSize = const Size(430, 1200);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);

      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(SystemChannels.platform, (call) async {
        if (call.method == 'Clipboard.setData') return null;
        return null;
      });
      addTearDown(() {
        TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
            .setMockMethodCallHandler(SystemChannels.platform, null);
      });

      final repo = _FakeInviteFleetRepository(
        vehicles: const [
          Vehicle(
            id: 10,
            licensePlate: 'HR55 AB 1422',
            make: 'Tata',
            model: 'Prima',
            status: 'ACTIVE',
          ),
        ],
      );

      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            fleetRepositoryProvider.overrideWithValue(repo),
          ],
          child: MaterialApp(
            theme: AppTheme.lightTheme,
            home: const InviteDriverScreen(),
          ),
        ),
      );
      await tester.pumpAndSettle();

      // New QR & WhatsApp invite components are visible
      expect(find.byType(QrImageView), findsOneWidget);
      expect(find.byKey(const Key('invite_code_text')), findsOneWidget);
      expect(find.text('VAHAN824'), findsOneWidget);
      expect(find.byKey(const Key('invite_expiry_text')), findsOneWidget);
      expect(find.text('Share on WhatsApp'), findsOneWidget);
      expect(find.text('Copy Invite Code / Link'), findsOneWidget);
      expect(find.text('Pre-assign Vehicle (Optional)'), findsOneWidget);

      // Old manual form controls must not appear
      expect(find.text('Driver Full Name *'), findsNothing);
      expect(find.text('Register Driver'), findsNothing);
      expect(find.text('Enter Driver Details Manually'), findsNothing);

      // Regenerate QR revokes old invite and displays new code
      await tester.ensureVisible(find.byKey(const Key('invite_regenerate_qr_button')));
      await tester.tap(find.byKey(const Key('invite_regenerate_qr_button')));
      await tester.pumpAndSettle();
      expect(repo.revokeCalls, 1);
      expect(repo.createCalls, 2);
      expect(find.text('VAHAN999'), findsOneWidget);

      // Copy button shows snackbar confirmation
      await tester.ensureVisible(find.byKey(const Key('invite_copy_button')));
      await tester.tap(find.byKey(const Key('invite_copy_button')));
      await tester.pumpAndSettle();
      expect(find.text('Invite code & link copied to clipboard'), findsOneWidget);
    });

    testWidgets('/fleet/add-driver route and AddDriverScreen render InviteDriverScreen',
        (WidgetTester tester) async {
      final repo = _FakeInviteFleetRepository();
      final router = GoRouter(
        initialLocation: '/fleet/add-driver',
        routes: [
          GoRoute(
            path: '/fleet/add-driver',
            builder: (_, __) => const AddDriverScreen(),
          ),
        ],
      );
      addTearDown(router.dispose);

      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            fleetRepositoryProvider.overrideWithValue(repo),
          ],
          child: MaterialApp.router(
            theme: AppTheme.lightTheme,
            routerConfig: router,
          ),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.byType(InviteDriverScreen), findsOneWidget);
      expect(find.byType(QrImageView), findsOneWidget);
      expect(find.text('Share on WhatsApp'), findsOneWidget);
      expect(find.text('Register Driver'), findsNothing);
    });
  });
}
