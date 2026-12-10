import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:fleetguard_owner/core/storage/offline_cache_service.dart';

void main() {
  group('OfflineCacheService & Safe Sync Queue', () {
    late OfflineCacheService cache;

    setUp(() {
      SharedPreferences.setMockInitialValues({});
      cache = OfflineCacheService();
    });

    test('persists and scopes snapshots by company_id', () async {
      await cache.writeJson('dashboard_kpis', {'active_trips': 4}, companyId: 10);
      await cache.writeJson('dashboard_kpis', {'active_trips': 9}, companyId: 20);

      final c10 = await cache.readJson('dashboard_kpis', companyId: 10);
      final c20 = await cache.readJson('dashboard_kpis', companyId: 20);

      expect(c10?.data['active_trips'], 4);
      expect(c20?.data['active_trips'], 9);
      expect(c10?.isStale(const Duration(minutes: 5)), isFalse);
    });

    test('enqueues, deduplicates, removes and clears safe pending actions', () async {
      await cache.enqueueSafeAction(
        PendingSyncAction(
          id: 'notif_read_5',
          type: 'MARK_NOTIFICATION_READ',
          endpoint: '/api/v1/notifications/5/read',
          method: 'PUT',
          createdAt: DateTime.utc(2026, 1, 1),
        ),
      );
      await cache.enqueueSafeAction(
        PendingSyncAction(
          id: 'notif_read_5',
          type: 'MARK_NOTIFICATION_READ',
          endpoint: '/api/v1/notifications/5/read',
          method: 'PUT',
          createdAt: DateTime.utc(2026, 1, 1),
        ),
      );

      var queue = await cache.getPendingActions();
      expect(queue.length, 1);
      expect(queue.first.endpoint, '/api/v1/notifications/5/read');

      await cache.removePendingAction('notif_read_5');
      queue = await cache.getPendingActions();
      expect(queue, isEmpty);
    });
  });
}
