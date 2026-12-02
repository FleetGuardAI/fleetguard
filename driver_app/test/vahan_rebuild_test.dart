import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:fleetguard_driver/core/config/theme/app_colors.dart';
import 'package:fleetguard_driver/core/config/theme/app_theme.dart';
import 'package:fleetguard_driver/core/widgets/image_preview.dart';
import 'package:fleetguard_driver/core/widgets/status_badge.dart';
import 'package:fleetguard_driver/models/offline_record.dart';

void main() {
  group('THE VAHAN Design System & Core Components', () {
    test('Theme uses White + Deep Green identity', () {
      final theme = AppTheme.lightTheme;
      expect(theme.colorScheme.primary, AppColors.primary);
      expect(theme.scaffoldBackgroundColor, AppColors.lightBackground);
    });

    testWidgets('StatusBadge renders semantic labels accurately', (tester) async {
      await tester.pumpWidget(
        MaterialApp(
          theme: AppTheme.lightTheme,
          home: Scaffold(
            body: Column(
              children: [
                StatusBadge.fromStatus('PENDING_APPROVAL'),
                StatusBadge.fromStatus('SUSPENDED'),
                StatusBadge.fromStatus('APPROVED'),
              ],
            ),
          ),
        ),
      );

      expect(find.text('PENDING APPROVAL'), findsOneWidget);
      expect(find.text('SUSPENDED'), findsOneWidget);
      expect(find.text('APPROVED'), findsOneWidget);
    });

    testWidgets('ImagePreview handles empty and malformed data URIs safely', (tester) async {
      await tester.pumpWidget(
        const MaterialApp(
          home: Scaffold(
            body: Column(
              children: [
                ImagePreview(source: ''),
                ImagePreview(source: 'data:image/jpeg;base64,NOT_VALID_BASE64!!!'),
              ],
            ),
          ),
        ),
      );

      expect(find.text('No image attached'), findsOneWidget);
      expect(find.text('Preview unavailable'), findsOneWidget);
    });

    test('OfflinePOD persists signatureBase64 and receiverName across map serialization', () {
      final now = DateTime.now().toUtc();
      final pod = OfflinePOD(
        tripId: '42',
        base64Image: 'cGhvdG8=',
        signatureBase64: 'c2lnbmF0dXJl',
        receiverName: 'Ramesh Verma',
        notes: 'Delivered intact',
        isSynced: false,
        createdAt: now,
      );

      final roundTrip = OfflinePOD.fromMap(pod.toMap());
      expect(roundTrip.tripId, '42');
      expect(roundTrip.signatureBase64, 'c2lnbmF0dXJl');
      expect(roundTrip.receiverName, 'Ramesh Verma');
      expect(roundTrip.notes, 'Delivered intact');
      expect(roundTrip.isSynced, isFalse);
    });
  });
}
