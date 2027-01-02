import 'dart:io';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

import 'package:fleetguard_driver/features/dashboard/presentation/providers/dashboard_providers.dart';
import 'package:fleetguard_driver/features/expense/data/expense_repository.dart';
import 'package:fleetguard_driver/features/expense/presentation/providers/expense_provider.dart';
import 'package:fleetguard_driver/features/expense/presentation/screens/create_expense_screen.dart';

class _FakeExpenseRepository extends ExpenseRepository {
  _FakeExpenseRepository() : super(Dio());

  int submitFuelReceiptCount = 0;
  File? lastReceiptFile;
  File? lastOdometerFile;
  int? lastManualOdoKm;
  double? lastCapturedLat;
  double? lastCapturedLng;
  DateTime? lastCapturedAt;

  @override
  Future<Map<String, dynamic>> processReceiptOcr(File file) async {
    return {
      'amount': 4850,
      'vendor': 'NH-48 HP Pump',
      'category': 'FUEL',
      'receipt_url': 'mock://receipt.jpg',
    };
  }

  @override
  Future<Map<String, dynamic>> submitFuelReceiptSubmission({
    required File receiptFile,
    File? odometerFile,
    int? odometerKmManual,
    double? capturedLat,
    double? capturedLng,
    DateTime? capturedAt,
    String? idempotencyKey,
  }) async {
    submitFuelReceiptCount += 1;
    lastReceiptFile = receiptFile;
    lastOdometerFile = odometerFile;
    lastManualOdoKm = odometerKmManual;
    lastCapturedLat = capturedLat;
    lastCapturedLng = capturedLng;
    lastCapturedAt = capturedAt;
    return {'id': 'mock-queue-id', 'status': 'PENDING'};
  }
}

void main() {
  testWidgets(
    'Live camera odometer capture button triggers directly and submits fuel receipt with GPS & optional manual km',
    (WidgetTester tester) async {
      tester.view.physicalSize = const Size(430, 1400);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);

      final tmpDir = Directory.systemTemp.createTempSync('fg_odo_test_');
      addTearDown(() {
        if (tmpDir.existsSync()) {
          tmpDir.deleteSync(recursive: true);
        }
      });

      // Minimal valid 1x1 PNG bytes so Image.file renders cleanly in widget tests
      const tinyPngBytes = <int>[
        0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A, 0x00, 0x00, 0x00, 0x0D,
        0x49, 0x48, 0x44, 0x52, 0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x01,
        0x08, 0x02, 0x00, 0x00, 0x00, 0x90, 0x77, 0x53, 0xDE, 0x00, 0x00, 0x00,
        0x0C, 0x49, 0x44, 0x41, 0x54, 0x08, 0xD7, 0x63, 0xF8, 0xCF, 0xC0, 0x00,
        0x00, 0x03, 0x01, 0x01, 0x00, 0x18, 0xDD, 0x8D, 0xB0, 0x00, 0x00, 0x00,
        0x00, 0x49, 0x45, 0x4E, 0x44, 0xAE, 0x42, 0x60, 0x82,
      ];
      final receiptFile = File('${tmpDir.path}/receipt.png')..writeAsBytesSync(tinyPngBytes);
      final odoFile = File('${tmpDir.path}/odometer.png')..writeAsBytesSync(tinyPngBytes);

      final fakeRepo = _FakeExpenseRepository();
      int cameraPickerCalls = 0;

      final router = GoRouter(
        initialLocation: '/create',
        routes: [
          GoRoute(
            path: '/',
            builder: (_, __) => const Scaffold(body: Text('Expenses Home')),
          ),
          GoRoute(
            path: '/create',
            builder: (_, __) => CreateExpenseScreen(
              receiptImagePicker: () async => receiptFile,
              cameraOdometerPicker: () async {
                cameraPickerCalls += 1;
                return odoFile;
              },
              captureLocationFn: () async => CapturedGpsPoint(
                latitude: 30.3165,
                longitude: 78.0322,
                capturedAt: DateTime.now().toUtc(),
              ),
            ),
          ),
        ],
      );

      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            expenseRepositoryProvider.overrideWithValue(fakeRepo),
            assignedVehicleProvider.overrideWith(
              (ref) async => {'id': 1, 'registration_number': 'HR55 AB 1422', 'model': 'Prima'},
            ),
            todayTripsProvider.overrideWith((ref) async => <dynamic>[]),
            driverExpensesProvider.overrideWith((ref) async => <Map<String, dynamic>>[]),
          ],
          child: MaterialApp.router(routerConfig: router),
        ),
      );
      await tester.pumpAndSettle();

      // Verify camera-only odometer card & optional manual field exist
      expect(find.byKey(const Key('odometer_capture_card')), findsOneWidget);
      expect(find.byKey(const Key('snap_odometer_button')), findsOneWidget);
      expect(find.text('Optional: Type km if meter is blurry'), findsOneWidget);

      // 1. Capture receipt photo (triggers OCR + silent GPS)
      await tester.tap(find.text('Take Photo of Receipt'));
      await tester.pumpAndSettle();

      // 2. Tap Snap Dashboard Odometer -> must trigger camera picker directly (no gallery sheet)
      await tester.ensureVisible(find.byKey(const Key('snap_odometer_button')));
      await tester.tap(find.byKey(const Key('snap_odometer_button')));
      await tester.pumpAndSettle();

      expect(cameraPickerCalls, 1);
      expect(find.text('Choose from Gallery'), findsNothing);
      expect(find.text('Dashboard odometer captured'), findsOneWidget);

      // 3. Fill required fuel liters & pump name (leave manual odometer blank to prove it's optional)
      await tester.enterText(
        find.widgetWithText(TextFormField, 'Volume (Litres) *'),
        '52',
      );
      await tester.enterText(
        find.widgetWithText(TextFormField, 'Fuel Station / Pump Name *'),
        'NH-48 HP Pump',
      );

      // 4. Submit expense claim
      final submitBtn = find.text('SUBMIT EXPENSE CLAIM');
      await tester.ensureVisible(submitBtn);
      await tester.tap(submitBtn);
      await tester.pumpAndSettle();

      expect(fakeRepo.submitFuelReceiptCount, 1);
      expect(fakeRepo.lastReceiptFile?.path, receiptFile.path);
      expect(fakeRepo.lastOdometerFile?.path, odoFile.path);
      expect(fakeRepo.lastManualOdoKm, isNull);
      expect(fakeRepo.lastCapturedLat, closeTo(30.3165, 0.0001));
      expect(fakeRepo.lastCapturedLng, closeTo(78.0322, 0.0001));
      expect(fakeRepo.lastCapturedAt, isNotNull);
    },
  );
}
