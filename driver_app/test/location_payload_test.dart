import 'package:flutter_test/flutter_test.dart';
import 'package:fleetguard_driver/core/utils/location_payload.dart';

void main() {
  group('validBatteryPercent', () {
    test('preserves valid battery percentages', () {
      expect(validBatteryPercent(0), 0);
      expect(validBatteryPercent(73), 73);
      expect(validBatteryPercent(100), 100);
      expect(validBatteryPercent(73.4), 73);
    });

    test('represents unavailable or out-of-range values as null', () {
      expect(validBatteryPercent(null), isNull);
      expect(validBatteryPercent(-1), isNull);
      expect(validBatteryPercent(101), isNull);
      expect(validBatteryPercent(double.nan), isNull);
    });
  });
}
