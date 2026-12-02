import 'package:flutter_test/flutter_test.dart';
import 'package:fleetguard_driver/core/utils/polyline_decoder.dart';

void main() {
  test('decodes the encoded route coordinates in latitude-longitude order', () {
    final points = decodePolyline('_p~iF~ps|U_ulLnnqC_mqNvxq`@');

    expect(points, hasLength(3));
    expect(points.first.latitude, closeTo(38.5, 0.00001));
    expect(points.first.longitude, closeTo(-120.2, 0.00001));
    expect(points.last.latitude, closeTo(43.252, 0.00001));
    expect(points.last.longitude, closeTo(-126.453, 0.00001));
  });

  test('rejects truncated or out-of-range route geometry', () {
    expect(() => decodePolyline('_p~i'), throwsFormatException);
    expect(() => decodePolyline('~~~~~?'), throwsFormatException);
  });
}
