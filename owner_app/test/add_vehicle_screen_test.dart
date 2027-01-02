import 'package:dio/dio.dart';
import 'package:fleetguard_owner/core/storage/offline_cache_service.dart';
import 'package:fleetguard_owner/core/theme/app_theme.dart';
import 'package:fleetguard_owner/features/fleet/data/fleet_repository.dart';
import 'package:fleetguard_owner/features/fleet/presentation/screens/add_truck_screen.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

class _FakeAddVehicleFleetRepository extends FleetRepository {
  Map<String, dynamic>? lastPayload;

  _FakeAddVehicleFleetRepository() : super(Dio(), OfflineCacheService());

  @override
  Future<Vehicle> addVehicle(Map<String, dynamic> data) async {
    lastPayload = data;
    return Vehicle(
      id: 42,
      licensePlate: (data['license_plate'] ?? 'MH12AB1234').toString(),
      make: (data['make'] ?? 'Tata').toString(),
      model: (data['model'] ?? 'Prima').toString(),
      status: 'ACTIVE',
      ownershipType: (data['ownership_type'] ?? 'OWNED').toString(),
      expectedMileageKmpl: (data['expected_mileage_kmpl'] as num?)?.toDouble(),
      currentOdometerKm: (data['current_odometer_km'] as num?)?.toDouble(),
    );
  }
}

void main() {
  group('AddTruckScreen expanded RC-first form', () {
    testWidgets(
        'renders Scan RC card, mileage/odometer fields, ownership toggle, and collapsible compliance dates',
        (WidgetTester tester) async {
      tester.view.physicalSize = const Size(430, 1400);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);

      final repo = _FakeAddVehicleFleetRepository();

      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            fleetRepositoryProvider.overrideWithValue(repo),
          ],
          child: MaterialApp(
            theme: AppTheme.lightTheme,
            home: const AddTruckScreen(),
          ),
        ),
      );
      await tester.pumpAndSettle();

      // 1. Top Scan / Upload RC card
      expect(find.byKey(const Key('add_vehicle_scan_rc_card')), findsOneWidget);
      expect(find.text('Scan / Upload RC (Auto-Fill)'), findsOneWidget);
      expect(find.byKey(const Key('add_vehicle_rc_camera_btn')), findsOneWidget);
      expect(find.byKey(const Key('add_vehicle_rc_gallery_btn')), findsOneWidget);

      // 2. Operational baselines: Expected Mileage, Odometer, Ownership toggle
      expect(find.byKey(const Key('add_vehicle_expected_mileage_field')), findsOneWidget);
      expect(find.byKey(const Key('add_vehicle_odometer_field')), findsOneWidget);
      expect(find.byKey(const Key('add_vehicle_ownership_owned')), findsOneWidget);
      expect(find.byKey(const Key('add_vehicle_ownership_attached')), findsOneWidget);

      // 3. Collapsible Compliance & Expiry Dates section (scroll into view inside lazy ListView)
      await tester.scrollUntilVisible(
        find.byKey(const Key('add_vehicle_compliance_tile')),
        200,
        scrollable: find.byType(Scrollable).first,
      );
      expect(find.byKey(const Key('add_vehicle_compliance_tile')), findsOneWidget);
      expect(find.text('Compliance & Expiry Dates (Optional)'), findsOneWidget);

      // Expand compliance tile and verify date + chassis/engine fields appear
      await tester.ensureVisible(find.byKey(const Key('add_vehicle_compliance_tile')));
      await tester.tap(find.byKey(const Key('add_vehicle_compliance_tile')));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('add_vehicle_insurance_expiry_field')), findsOneWidget);
      expect(find.byKey(const Key('add_vehicle_fitness_expiry_field')), findsOneWidget);
      expect(find.byKey(const Key('add_vehicle_puc_expiry_field')), findsOneWidget);
      expect(find.byKey(const Key('add_vehicle_permit_expiry_field')), findsOneWidget);
      expect(find.byKey(const Key('add_vehicle_chassis_field')), findsOneWidget);
      expect(find.byKey(const Key('add_vehicle_engine_field')), findsOneWidget);

      // 4. Fill form & submit with Attached / Market ownership
      await tester.ensureVisible(find.widgetWithText(TextFormField, 'Registration Number *'));
      await tester.enterText(
        find.widgetWithText(TextFormField, 'Registration Number *'),
        'HR55AB9900',
      );
      await tester.enterText(
        find.widgetWithText(TextFormField, 'Make / Manufacturer *'),
        'Tata Motors',
      );
      await tester.enterText(
        find.byKey(const Key('add_vehicle_expected_mileage_field')),
        '4.5',
      );
      await tester.enterText(
        find.byKey(const Key('add_vehicle_odometer_field')),
        '51000',
      );
      await tester.tap(find.byKey(const Key('add_vehicle_ownership_attached')));
      await tester.pumpAndSettle();

      await tester.ensureVisible(find.byKey(const Key('add_vehicle_submit_button')));
      await tester.tap(find.byKey(const Key('add_vehicle_submit_button')));
      await tester.pumpAndSettle();

      expect(repo.lastPayload, isNotNull);
      expect(repo.lastPayload!['license_plate'], 'HR55AB9900');
      expect(repo.lastPayload!['expected_mileage_kmpl'], 4.5);
      expect(repo.lastPayload!['current_odometer_km'], 51000.0);
      expect(repo.lastPayload!['ownership_type'], 'ATTACHED');
    });
  });
}
