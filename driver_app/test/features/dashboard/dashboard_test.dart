import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'package:fleetguard_driver/core/widgets/bottom_navigation.dart';
import 'package:fleetguard_driver/features/dashboard/presentation/providers/dashboard_providers.dart';
import 'package:fleetguard_driver/features/dashboard/presentation/screens/dashboard_screen.dart';
import 'package:fleetguard_driver/features/notifications/data/notification_repository.dart';
import 'package:fleetguard_driver/l10n/driver_strings.dart';
import 'package:fleetguard_driver/theme/sc1_theme.dart';

void main() {
  setUpAll(() {
    GoogleFonts.config.allowRuntimeFetching = false;
  });

  setUp(() {
    SharedPreferences.setMockInitialValues({});
  });

  Map<String, dynamic> sampleProfile() => {
        'name': 'Arnav Chauhan',
        'phone_number': '+919876543210',
        'company_name': 'SC1 Transport',
        'owner_name': 'Suryansh',
        'owner_phone': '+919811122233',
        'duty_status': 'ON_DUTY',
        'verification_status': 'APPROVED',
      };

  Map<String, dynamic> sampleVehicle() => {
        'id': 1,
        'registration_number': 'UP12AZ2390',
        'make': 'Ashok Leyland',
        'model': '2820',
        'current_odometer': 142390,
      };

  List<dynamic> sampleTrips({String status = 'IN_PROGRESS'}) => [
        {
          'id': 42,
          'trip_id': 'TRP-42',
          'vehicle_registration': 'UP12AZ2390',
          'origin_location': 'Delhi, India',
          'destination_location': 'Dehradun, Uttarakhand',
          'planned_distance': 182,
          'highway': 'NH-58',
          'status': status,
          'current_speed_kmh': 52,
        },
      ];

  Widget buildSubject({
    List<dynamic>? trips,
    VoidCallback? onUploadOdometer,
    VoidCallback? onLogDieselBill,
    VoidCallback? onLogCashExpense,
    Future<void> Function(int tripId, bool isPaused)? onPauseResumeTrip,
    Future<void> Function(int tripId)? onCompleteTrip,
    Future<void> Function(int? nextTripId)? onStartTrip,
    Future<void> Function(String phone)? onCallOwner,
    VoidCallback? onHelpSupport,
    VoidCallback? onSos,
    List<dynamic>? notifications,
  }) {
    return ProviderScope(
      overrides: [
        driverProfileProvider.overrideWith((ref) async => sampleProfile()),
        assignedVehicleProvider.overrideWith((ref) async => sampleVehicle()),
        todayTripsProvider.overrideWith((ref) async => trips ?? sampleTrips()),
        notificationsProvider
            .overrideWith((ref) async => notifications ?? const []),
      ],
      child: MaterialApp(
        home: Scaffold(
          body: DashboardScreen(
            enableBackgroundServices: false,
            onUploadOdometer: onUploadOdometer,
            onLogDieselBill: onLogDieselBill,
            onLogCashExpense: onLogCashExpense,
            onPauseResumeTrip: onPauseResumeTrip,
            onCompleteTrip: onCompleteTrip,
            onStartTrip: onStartTrip,
            onCallOwner: onCallOwner,
            onHelpSupport: onHelpSupport,
            onSos: onSos,
          ),
          bottomNavigationBar: VahanBottomNavigation(
            selectedIndex: 0,
            onDestinationSelected: (_) {},
          ),
        ),
      ),
    );
  }

  group('SC1 Theme formatting helpers', () {
    test('formatIndianNumber applies Indian digit grouping accurately', () {
      expect(formatIndianNumber(0), '0');
      expect(formatIndianNumber(999), '999');
      expect(formatIndianNumber(1000), '1,000');
      expect(formatIndianNumber(142390), '1,42,390');
      expect(formatIndianNumber(1234567), '12,34,567');
    });

    test('formatIndianPlate inserts standard spacing', () {
      expect(formatIndianPlate('UP12AZ2390'), 'UP 12 AZ 2390');
      expect(formatIndianPlate('UP 12 AZ 2390'), 'UP 12 AZ 2390');
    });
  });

  group('SC1 Driver Home Screen & Bilingual Toggle', () {
    testWidgets(
      'renders all English sections cleanly at 360x780 with zero overflow',
      (tester) async {
        tester.view.physicalSize = const Size(360, 780);
        tester.view.devicePixelRatio = 1.0;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);

        await tester.pumpWidget(buildSubject());
        await tester.pumpAndSettle();

        expect(find.text('SC1 Driver'), findsOneWidget);
        expect(find.text('Namaste, Arnav'), findsOneWidget);
        expect(find.text('SOS'), findsOneWidget);
        expect(find.text('Truck & Trip'), findsOneWidget);
        expect(find.text('UP 12 AZ 2390'), findsOneWidget);
        expect(find.text('Ashok Leyland 2820'), findsOneWidget);
        expect(find.text('Delhi → Dehradun'), findsOneWidget);
        expect(find.text('182 km • NH-58 • Trip Active'), findsOneWidget);
        expect(find.text('In Transit • 52 km/h'), findsOneWidget);
        expect(find.text('Pause Trip'), findsOneWidget);
        expect(find.text('Complete Trip'), findsOneWidget);
        expect(find.text('Odometer & Diesel'), findsOneWidget);
        expect(find.text('Odometer'), findsOneWidget);
        expect(find.text('1,42,390 km'), findsOneWidget);
        expect(find.text('Upload Photo'), findsOneWidget);
        expect(find.text('Log Diesel Bill'), findsOneWidget);
        expect(find.text('₹ Log Cash Expense'), findsOneWidget);
        expect(find.text('(Toll, Food, Repair)'), findsOneWidget);
        expect(find.text('Owner Message (Suryansh):'), findsOneWidget);
        expect(
          find.text('Check phone GPS - connection is inactive'),
          findsOneWidget,
        );
        expect(find.text('Call Owner'), findsOneWidget);
        expect(find.text('Help & Support'), findsOneWidget);
        expect(find.text('My Trip'), findsOneWidget);
        expect(find.text('Expenses'), findsOneWidget);
        expect(find.text('My Truck'), findsOneWidget);
        expect(find.text('Help'), findsOneWidget);
        expect(tester.takeException(), isNull);
      },
    );

    testWidgets(
      'tapping हिन्दी updates all strings immediately, persists preference, and has zero overflow at 360x780',
      (tester) async {
        tester.view.physicalSize = const Size(360, 780);
        tester.view.devicePixelRatio = 1.0;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);

        await tester.pumpWidget(buildSubject());
        await tester.pumpAndSettle();

        await tester.tap(find.byKey(const ValueKey('lang_hi')));
        await tester.pumpAndSettle();

        expect(find.text('नमस्ते, Arnav'), findsOneWidget);
        expect(find.text('ट्रक और ट्रिप'), findsOneWidget);
        expect(find.text('182 km • NH-58 • ट्रिप चालू'), findsOneWidget);
        expect(find.text('चल रही है • 52 km/h'), findsOneWidget);
        expect(find.text('ट्रिप रोकें'), findsOneWidget);
        expect(find.text('ट्रिप पूरी करें'), findsOneWidget);
        expect(find.text('ओडोमीटर और डीजल'), findsOneWidget);
        expect(find.text('ओडोमीटर'), findsOneWidget);
        expect(find.text('फोटो अपलोड'), findsOneWidget);
        expect(find.text('डीजल बिल डालें'), findsOneWidget);
        expect(find.text('₹ नकद खर्चा लिखें'), findsOneWidget);
        expect(find.text('(टोल, खाना, रिपेयर)'), findsOneWidget);
        expect(find.text('मालिक का संदेश (Suryansh):'), findsOneWidget);
        expect(
          find.text('फोन का जीपीएस चेक करें - कनेक्शन बंद है'),
          findsOneWidget,
        );
        expect(find.text('मालिक को कॉल करें'), findsOneWidget);
        expect(find.text('मदद और सहायता'), findsOneWidget);
        expect(find.text('मेरी ट्रिप'), findsOneWidget);
        expect(find.text('खर्चे'), findsOneWidget);
        expect(find.text('मेरा ट्रक'), findsOneWidget);
        expect(find.text('मदद'), findsOneWidget);
        expect(tester.takeException(), isNull);

        // Verify persistence in SharedPreferences
        final prefs = await SharedPreferences.getInstance();
        expect(prefs.getString('driver_app_locale'), 'hi');

        // Verify fresh controller restores saved locale
        final reloaded = DriverLocaleController();
        await reloaded.loadLocale();
        expect(reloaded.state, DriverLocale.hi);
      },
    );

    testWidgets(
      'all action callbacks remain wired and fire correctly',
      (tester) async {
        tester.view.physicalSize = const Size(390, 844);
        tester.view.devicePixelRatio = 1.0;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);

        bool uploadCalled = false;
        bool dieselCalled = false;
        bool cashCalled = false;
        bool helpCalled = false;
        bool sosCalled = false;
        int? pausedTripId;
        int? completedTripId;
        String? calledPhone;

        await tester.pumpWidget(
          buildSubject(
            onUploadOdometer: () => uploadCalled = true,
            onLogDieselBill: () => dieselCalled = true,
            onLogCashExpense: () => cashCalled = true,
            onPauseResumeTrip: (id, _) async => pausedTripId = id,
            onCompleteTrip: (id) async => completedTripId = id,
            onCallOwner: (phone) async => calledPhone = phone,
            onHelpSupport: () => helpCalled = true,
            onSos: () => sosCalled = true,
          ),
        );
        await tester.pumpAndSettle();

        await tester.tap(find.byKey(const ValueKey('btn_sos')));
        await tester.pump();
        expect(sosCalled, isTrue);

        await tester.tap(find.byKey(const ValueKey('btn_pause_resume_trip')));
        await tester.pump();
        expect(pausedTripId, 42);

        await tester.tap(find.byKey(const ValueKey('btn_complete_trip')));
        await tester.pumpAndSettle();
        expect(find.text('Complete Trip?'), findsOneWidget);
        await tester.tap(find.text('Confirm'));
        await tester.pumpAndSettle();
        expect(completedTripId, 42);

        await tester.ensureVisible(find.byKey(const ValueKey('btn_upload_photo')));
        await tester.tap(find.byKey(const ValueKey('btn_upload_photo')));
        await tester.pump();
        expect(uploadCalled, isTrue);

        await tester.ensureVisible(find.byKey(const ValueKey('btn_log_diesel_bill')));
        await tester.tap(find.byKey(const ValueKey('btn_log_diesel_bill')));
        await tester.pump();
        expect(dieselCalled, isTrue);

        await tester.ensureVisible(find.byKey(const ValueKey('btn_log_cash_expense')));
        await tester.tap(find.byKey(const ValueKey('btn_log_cash_expense')));
        await tester.pump();
        expect(cashCalled, isTrue);

        await tester.ensureVisible(find.byKey(const ValueKey('btn_call_owner')));
        await tester.tap(find.byKey(const ValueKey('btn_call_owner')));
        await tester.pump();
        expect(calledPhone, '+919811122233');

        await tester.ensureVisible(find.byKey(const ValueKey('btn_help_support')));
        await tester.tap(find.byKey(const ValueKey('btn_help_support')));
        await tester.pump();
        expect(helpCalled, isTrue);
      },
    );

    testWidgets('shows No Active Trip fallback and Start Trip button',
        (tester) async {
      bool startCalled = false;
      await tester.pumpWidget(
        buildSubject(
          trips: const [],
          onStartTrip: (_) async => startCalled = true,
        ),
      );
      await tester.pumpAndSettle();

      expect(find.text('No Active Trip'), findsOneWidget);
      expect(find.text('Start Trip'), findsOneWidget);

      await tester.tap(find.byKey(const ValueKey('btn_start_trip')));
      await tester.pump();
      expect(startCalled, isTrue);
    });
  });
}
