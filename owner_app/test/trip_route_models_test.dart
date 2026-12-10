import 'package:flutter_test/flutter_test.dart';
import 'package:fleetguard_owner/features/tracking/data/tracking_repository.dart';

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

    test('classifies fresh, recent and stale telemetry timestamps accurately', () {
      final now = DateTime.now().toUtc();
      final live = LiveDriverLocation(
        driverId: 10,
        driverName: 'Live Driver',
        lat: 19.0760,
        lng: 72.8777,
        lastUpdated: now.subtract(const Duration(seconds: 30)),
      );
      final recent = LiveDriverLocation(
        driverId: 11,
        driverName: 'Recent Driver',
        lat: 19.0760,
        lng: 72.8777,
        lastUpdated: now.subtract(const Duration(minutes: 5)),
      );
      final stale = LiveDriverLocation(
        driverId: 12,
        driverName: 'Stale Driver',
        lat: 19.0760,
        lng: 72.8777,
        lastUpdated: now.subtract(const Duration(minutes: 30)),
      );

      expect(live.freshness, GpsFreshness.live);
      expect(recent.freshness, GpsFreshness.lastKnown);
      expect(stale.freshness, GpsFreshness.stale);
    });

    test('parses TrackingBreadcrumbPoint from backend history JSON', () {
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
    });
  });
}
