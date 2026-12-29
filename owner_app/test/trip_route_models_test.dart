import 'package:flutter_test/flutter_test.dart';
import 'package:fleetguard_owner/features/tracking/data/tracking_repository.dart';
import 'package:fleetguard_owner/features/tracking/presentation/providers/tracking_provider.dart';

void main() {
  group('GPS Freshness & Real Coordinate Guards', () {
    test('treats missing or (0,0) coordinates as UNAVAILABLE without fake coords', () {
      final zeroLoc = LiveDriverLocation.fromJson({
        'driver_id': 1,
        'driver_name': 'Suresh',
        'latitude': 0.0,
        'longitude': 0.0,
      });
      final nullLoc = LiveDriverLocation.fromJson({
        'driver_id': 2,
        'driver_name': 'Mahesh',
      });

      expect(zeroLoc.hasCoordinates, isFalse);
      expect(zeroLoc.freshness, GpsFreshness.unavailable);
      expect(nullLoc.hasCoordinates, isFalse);
      expect(nullLoc.freshness, GpsFreshness.unavailable);
    });

    test('aligns freshness on unified thresholds and rejects null/future timestamps', () {
      final now = DateTime.now().toUtc();
      final live = LiveDriverLocation(
        driverId: 10,
        driverName: 'Live Driver',
        lat: 19.0760,
        lng: 72.8777,
        lastUpdated: now.subtract(const Duration(minutes: 10)),
      );
      final stale = LiveDriverLocation(
        driverId: 11,
        driverName: 'Stale Driver',
        lat: 19.0760,
        lng: 72.8777,
        lastUpdated: now.subtract(const Duration(minutes: 30)),
      );
      final offlineOld = LiveDriverLocation(
        driverId: 12,
        driverName: 'Offline Driver',
        lat: 19.0760,
        lng: 72.8777,
        lastUpdated: now.subtract(const Duration(hours: 26)),
      );
      final noTimestamp = LiveDriverLocation(
        driverId: 13,
        driverName: 'No Timestamp',
        lat: 19.0760,
        lng: 72.8777,
      );
      final futureLoc = LiveDriverLocation(
        driverId: 14,
        driverName: 'Future Driver',
        lat: 19.0760,
        lng: 72.8777,
        lastUpdated: now.add(const Duration(minutes: 10)),
      );

      expect(live.freshnessAt(now), GpsFreshness.live);
      expect(live.freshnessLabel, 'LIVE');
      expect(stale.freshnessAt(now), GpsFreshness.stale);
      expect(stale.freshnessLabel, 'STALE');
      expect(offlineOld.freshnessAt(now), GpsFreshness.unavailable);
      expect(noTimestamp.freshnessAt(now), GpsFreshness.unavailable);
      expect(futureLoc.freshnessAt(now), GpsFreshness.unavailable);
    });

    test('WS merge preserves vehicleRegistration and blocks older REST overwrites', () {
      final now = DateTime.now().toUtc();
      final t1 = now.subtract(const Duration(minutes: 5));
      final t2 = now.subtract(const Duration(minutes: 1));
      final olderT = now.subtract(const Duration(minutes: 10));

      final map = <int, LiveDriverLocation>{
        5: LiveDriverLocation(
          driverId: 5,
          driverName: 'Ramesh',
          lat: 26.9124,
          lng: 75.7873,
          vehicleId: 99,
          vehicleRegistration: 'RJ14-TR-5555',
          dutyStatus: 'ON_DUTY',
          lastUpdated: t1,
        ),
      };

      // WS delta arrives without vehicleRegistration -> preserved from existing entry
      mergeLiveLocationUpdate(
        map,
        LiveDriverLocation(
          driverId: 5,
          driverName: 'Ramesh',
          lat: 26.9200,
          lng: 75.8000,
          speedKmh: 52.0,
          lastUpdated: t2,
        ),
        nowUtc: now,
      );
      expect(map[5]!.lat, closeTo(26.9200, 0.0001));
      expect(map[5]!.vehicleId, 99);
      expect(map[5]!.vehicleRegistration, 'RJ14-TR-5555');

      // Stale REST poll (olderT < t2) MUST NOT overwrite newer WS location
      mergeLiveLocationUpdate(
        map,
        LiveDriverLocation(
          driverId: 5,
          driverName: 'Ramesh',
          lat: 26.1000,
          lng: 75.1000,
          vehicleId: 99,
          vehicleRegistration: 'RJ14-TR-5555',
          lastUpdated: olderT,
        ),
        nowUtc: now,
      );
      expect(map[5]!.lat, closeTo(26.9200, 0.0001));
      expect(map[5]!.lastUpdated, t2);
    });

    test('TrackingBreadcrumbPoint parses valid JSON and rejects missing/(0,0) coords', () {
      final pt = TrackingBreadcrumbPoint.fromJson({
        'latitude': 26.2389,
        'longitude': 73.0243,
        'speed': 54.5,
        'timestamp': '2026-12-10T10:15:00Z',
      });
      expect(pt.lat, closeTo(26.2389, 0.0001));
      expect(pt.lng, closeTo(73.0243, 0.0001));
      expect(pt.speed, 54.5);
      expect(pt.timestamp, isNotNull);

      expect(TrackingBreadcrumbPoint.tryFromJson({'speed': 10.0}), isNull);
      expect(
        TrackingBreadcrumbPoint.tryFromJson({'latitude': 0.0, 'longitude': 0.0}),
        isNull,
      );
      expect(
        () => TrackingBreadcrumbPoint.fromJson({}),
        throwsFormatException,
      );
    });
  });
}
