import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'package:fleetguard_driver/features/dashboard/presentation/providers/dashboard_providers.dart';
import 'package:fleetguard_driver/features/expense/presentation/providers/expense_provider.dart';
import 'package:fleetguard_driver/features/expense/presentation/screens/expense_list_screen.dart';
import 'package:fleetguard_driver/features/wallet/presentation/providers/wallet_provider.dart';
import 'package:fleetguard_driver/l10n/driver_strings.dart';

void main() {
  setUpAll(() {
    GoogleFonts.config.allowRuntimeFetching = false;
  });

  setUp(() {
    SharedPreferences.setMockInitialValues({});
  });

  group('2-Bucket Hisaab helpers', () {
    test('classifyExpenseBucket separates Driver Pay vs Vehicle Spend', () {
      expect(
        classifyExpenseBucket({'category': 'SALARY', 'title': 'Jan Salary'}),
        ExpenseBucket.driverPay,
      );
      expect(
        classifyExpenseBucket({'category': 'FOOD_ALLOWANCE', 'title': 'Bhatta'}),
        ExpenseBucket.driverPay,
      );
      expect(
        classifyExpenseBucket({'category': 'ADVANCE', 'title': 'Trip advance'}),
        ExpenseBucket.driverPay,
      );
      expect(
        classifyExpenseBucket({'category': 'FUEL', 'title': 'HP Petrol Pump'}),
        ExpenseBucket.vehicleSpend,
      );
      expect(
        classifyExpenseBucket({'category': 'REPAIR', 'title': 'Truck wash'}),
        ExpenseBucket.vehicleSpend,
      );
      expect(
        classifyExpenseBucket({'category': 'TOLL', 'title': 'NH-58 Toll'}),
        ExpenseBucket.vehicleSpend,
      );
    });

    test('cleanExpenseTitle removes empty GST placeholders', () {
      expect(
        cleanExpenseTitle('HP Petrol Pump (GST: )', 'Diesel'),
        'HP Petrol Pump',
      );
      expect(
        cleanExpenseTitle('Dhaba (GST: N/A)', 'Bhatta'),
        'Dhaba',
      );
      expect(cleanExpenseTitle('(GST: )', 'Expense'), 'Expense');
    });

    test('formatRupeeIndian applies Indian grouping and hides .00', () {
      expect(formatRupeeIndian(18500), '₹18,500');
      expect(formatRupeeIndian(42000.00), '₹42,000');
      expect(formatRupeeIndian(142390), '₹1,42,390');
      expect(formatRupeeIndian(500.5), '₹500.50');
    });
  });

  group('ExpenseListScreen 2-Bucket Hisaab UI', () {
    final jan2027 = DateTime(2027, 1, 2);

    List<Map<String, dynamic>> sampleExpenses() => [
          {
            'id': 1,
            'category': 'SALARY',
            'title': 'January Salary',
            'amount': 18500,
            'status': 'APPROVED',
            'expense_date': '2027-01-01T10:00:00Z',
          },
          {
            'id': 2,
            'category': 'FOOD_ALLOWANCE',
            'title': 'Highway Dhaba Bhatta (GST: )',
            'amount': 1500,
            'status': 'PENDING_REVIEW',
            'expense_date': '2027-01-01T15:30:00Z',
          },
          {
            'id': 3,
            'category': 'FUEL',
            'title': 'HP Petrol Pump (GST: )',
            'amount': 42000,
            'status': 'APPROVED',
            'expense_date': '2027-01-01T18:00:00Z',
          },
          {
            'id': 4,
            'category': 'REPAIR',
            'title': 'Tyre Puncture',
            'amount': 2000,
            'status': 'PENDING_REVIEW',
            'expense_date': '2027-01-01T19:00:00Z',
          },
          {
            'id': 5,
            'category': 'FOOD_ALLOWANCE',
            'title': 'Late Night Tea',
            'amount': 500,
            'status': 'REJECTED',
            'rejection_reason': 'No valid receipt',
            'expense_date': '2027-01-01T20:00:00Z',
          },
          {
            'id': 6,
            'category': 'FUEL',
            'title': 'Indian Oil Dec',
            'amount': 12000,
            'status': 'APPROVED',
            'expense_date': '2026-12-20T12:00:00Z',
          },
        ];

    Widget buildSubject({DriverLocale locale = DriverLocale.en}) {
      return ProviderScope(
        overrides: [
          driverLocaleProvider.overrideWith(
            (ref) => DriverLocaleController(initialLocale: locale),
          ),
          driverProfileProvider.overrideWith(
            (ref) async => {'name': 'Arnav Chauhan'},
          ),
          walletSummaryProvider.overrideWith((ref) async => {}),
          driverExpensesProvider.overrideWith((ref) async => sampleExpenses()),
        ],
        child: MaterialApp(
          home: ExpenseListScreen(initialMonth: jan2027),
        ),
      );
    }

    testWidgets(
      'renders 2-Bucket totals, filters by bucket/status, switches month, zero overflow at 360x780',
      (tester) async {
        tester.view.physicalSize = const Size(360, 780);
        tester.view.devicePixelRatio = 1.0;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);

        await tester.pumpWidget(buildSubject());
        await tester.pumpAndSettle();

        expect(find.text('My Expenses'), findsOneWidget);
        expect(find.text('Monthly Hisaab'), findsOneWidget);
        expect(find.text('Driver Pay'), findsOneWidget);
        expect(find.text('Vehicle Spend'), findsOneWidget);
        expect(find.text('₹18,500'), findsAtLeastNWidgets(1));
        expect(find.text('₹42,000'), findsAtLeastNWidgets(1));
        expect(find.text('All (5)'), findsOneWidget);
        expect(find.text('Pending (2)'), findsOneWidget);
        expect(find.text('Approved (2)'), findsOneWidget);
        expect(find.text('Rejected (1)'), findsOneWidget);
        // Empty (GST: ) stripped cleanly (scroll to lazy ListView items)
        await tester.scrollUntilVisible(
          find.text('HP Petrol Pump'),
          200,
          scrollable: find.byType(Scrollable).first,
        );
        expect(find.text('HP Petrol Pump'), findsOneWidget);
        await tester.scrollUntilVisible(
          find.text('Highway Dhaba Bhatta'),
          200,
          scrollable: find.byType(Scrollable).first,
        );
        expect(find.text('Highway Dhaba Bhatta'), findsOneWidget);
        expect(find.textContaining('(GST:'), findsNothing);
        expect(tester.takeException(), isNull);

        // Scroll back to top to tap Driver Pay bucket
        await tester.drag(find.byType(ListView).first, const Offset(0, 600));
        await tester.pumpAndSettle();

        // Tap Driver Pay bucket to filter
        await tester.tap(find.byKey(const ValueKey('bucket_driver_pay')));
        await tester.pumpAndSettle();
        expect(find.text('All (3)'), findsOneWidget);
        expect(find.text('HP Petrol Pump'), findsNothing);

        // Tap Rejected chip to see rejection box + Edit & Resubmit
        await tester.tap(find.byKey(const ValueKey('chip_REJECTED')));
        await tester.pumpAndSettle();
        expect(find.text('No valid receipt'), findsOneWidget);
        expect(find.text('Edit & Resubmit'), findsOneWidget);

        // Clear bucket and switch to previous month (Dec 2026)
        await tester.tap(find.byKey(const ValueKey('bucket_driver_pay')));
        await tester.tap(find.byKey(const ValueKey('chip_ALL')));
        await tester.tap(find.byKey(const ValueKey('btn_month_prev')));
        await tester.pumpAndSettle();
        expect(find.text('Dec 2026'), findsOneWidget);
        expect(find.text('Indian Oil Dec'), findsOneWidget);
        expect(find.text('All (1)'), findsOneWidget);
        expect(tester.takeException(), isNull);
      },
    );

    testWidgets('renders Hindi strings cleanly at 360x780', (tester) async {
      tester.view.physicalSize = const Size(360, 780);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);

      await tester.pumpWidget(buildSubject(locale: DriverLocale.hi));
      await tester.pumpAndSettle();

      expect(find.text('खर्चे और हिसाब'), findsOneWidget);
      expect(find.text('महीने का हिसाब'), findsOneWidget);
      expect(find.text('मेरा पैसा'), findsOneWidget);
      expect(find.text('गाड़ी का खर्च'), findsOneWidget);
      expect(find.text('खर्चा जोड़ें'), findsOneWidget);
      expect(find.text('सुधारें और भेजें'), findsOneWidget);
      expect(tester.takeException(), isNull);
    });
  });
}
