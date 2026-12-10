import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:fleetguard_owner/core/theme/app_theme.dart';
import 'package:fleetguard_owner/core/widgets/vahan_components.dart';

void main() {
  group('THE VAHAN Design System Components', () {
    testWidgets('renders VahanCard, VahanKpiTile and VahanStatusBadge cleanly',
        (WidgetTester tester) async {
      final searchCtrl = TextEditingController();
      addTearDown(searchCtrl.dispose);

      await tester.pumpWidget(
        ProviderScope(
          child: MaterialApp(
            theme: AppTheme.lightTheme,
            home: Scaffold(
              body: SingleChildScrollView(
                child: Column(
                  children: [
                    VahanSearchFilterBar(
                      controller: searchCtrl,
                      hintText: 'Search...',
                      onChanged: (_) {},
                    ),
                    const VahanKpiTile(
                      label: 'Active Trips',
                      value: '12',
                      icon: Icons.route_rounded,
                      subtitle: 'Live Fleet',
                    ),
                    VahanStatusBadge.semantic('APPROVED'),
                    VahanStatusBadge.semantic('REJECTED'),
                  ],
                ),
              ),
            ),
          ),
        ),
      );

      expect(find.text('Active Trips'), findsOneWidget);
      expect(find.text('12'), findsOneWidget);
      expect(find.text('APPROVED'), findsOneWidget);
      expect(find.text('REJECTED'), findsOneWidget);
    });
  });
}
