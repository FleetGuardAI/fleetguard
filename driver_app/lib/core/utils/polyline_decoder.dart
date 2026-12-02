import 'package:google_maps_flutter/google_maps_flutter.dart';

/// Decodes an encoded polyline string (Google / OSRM algorithm) into a list of [LatLng] points.
List<LatLng> decodePolyline(String encoded) {
  final List<LatLng> points = [];
  var index = 0;
  var lat = 0;
  var lng = 0;

  int readDelta() {
    var result = 0;
    var shift = 0;
    while (true) {
      if (index >= encoded.length) {
        throw const FormatException('Truncated encoded polyline');
      }
      final byte = encoded.codeUnitAt(index++) - 63;
      if (byte < 0 || byte > 63) {
        throw const FormatException('Invalid encoded polyline character');
      }
      result |= (byte & 0x1f) << shift;
      shift += 5;
      if (shift > 35) {
        throw const FormatException('Encoded polyline coordinate is too large');
      }
      if (byte < 0x20) break;
    }
    return (result & 1) != 0 ? ~(result >> 1) : result >> 1;
  }

  while (index < encoded.length) {
    lat += readDelta();
    lng += readDelta();
    final latitude = lat / 1E5;
    final longitude = lng / 1E5;
    if (latitude < -90 ||
        latitude > 90 ||
        longitude < -180 ||
        longitude > 180) {
      throw const FormatException(
        'Encoded polyline contains an out-of-range coordinate',
      );
    }
    points.add(LatLng(latitude, longitude));
  }
  return points;
}
