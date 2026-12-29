import 'dart:async';
import 'dart:convert';
import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:geolocator/geolocator.dart';
import 'package:web_socket_channel/web_socket_channel.dart';

import '../../../../core/config/app_config.dart';
import '../../../../core/network/api_client.dart';
import '../../../../core/network/api_endpoints.dart';
import '../../../../core/storage/secure_storage.dart';
import '../../../../core/utils/logger.dart';
import '../../../../models/offline_record.dart';
import '../../../../services/sync_service.dart';

final trackingServiceProvider = Provider<TrackingService>((ref) {
  final apiClient = ref.watch(apiClientProvider);
  return TrackingService(apiClient.dio);
});

@Deprecated('Use LocationService for background GPS tracking instead')
class TrackingService {
  TrackingService(this._dio);

  final Dio _dio;
  WebSocketChannel? _channel;
  StreamSubscription<Position>? _positionSubscription;

  Future<void> startTracking() async {
    var permission = await Geolocator.checkPermission();
    if (permission == LocationPermission.denied) {
      permission = await Geolocator.requestPermission();
      if (permission == LocationPermission.denied) {
        throw Exception('Location permissions are denied');
      }
    }
    if (permission == LocationPermission.deniedForever) {
      throw Exception('Location permissions are permanently denied');
    }

    final driverId = await SecureStorage.getDriverId();
    final token = await SecureStorage.getAccessToken();
    if (driverId == null || token == null || token.isEmpty) {
      AppLogger.warning('Tracking skipped: unauthenticated driver session');
      return;
    }

    await _positionSubscription?.cancel();
    await _channel?.sink.close();

    final wsUrl = '${AppConfig.wsBaseUrl}/api/v1/ws/driver/$driverId?token=$token';
    _channel = WebSocketChannel.connect(Uri.parse(wsUrl));

    const locationSettings = LocationSettings(
      accuracy: LocationAccuracy.high,
      distanceFilter: 10,
    );

    _positionSubscription = Geolocator.getPositionStream(locationSettings: locationSettings).listen(
      (Position position) {
        if (position.isMocked) {
          AppLogger.warning('Ignored mocked GPS coordinate');
          return;
        }
        if (position.accuracy > 100.0) {
          AppLogger.warning('Ignored low-accuracy GPS fix (${position.accuracy}m)');
          return;
        }
        _sendLocation(position, driverId);
        _uploadLocationBatch(position);
      },
      onError: (e) => AppLogger.error('Geolocator stream error: $e'),
    );
  }

  void _sendLocation(Position position, int driverId) {
    try {
      if (_channel != null) {
        _channel!.sink.add(jsonEncode({
          'type': 'location_update',
          'driver_id': driverId,
          'lat': position.latitude,
          'lng': position.longitude,
        }));
      }
    } catch (_) {}
  }

  Future<void> _uploadLocationBatch(Position position) async {
    try {
      await _dio.post(ApiEndpoints.locationBatch, data: {
        'locations': [
          {
            'latitude': position.latitude,
            'longitude': position.longitude,
            'speed': position.speed,
            'heading': position.heading,
            'accuracy': position.accuracy,
            'timestamp': DateTime.now().toUtc().toIso8601String(),
            'source': 'PHONE_GPS',
          }
        ]
      });
    } catch (e) {
      AppLogger.warning('Batch GPS upload failed, buffering offline: $e');
      try {
        final sync = await SyncService.init();
        await sync.saveLocation(OfflineLocation(
          latitude: position.latitude,
          longitude: position.longitude,
          speed: position.speed,
          heading: position.heading,
          isSynced: false,
          timestamp: DateTime.now().toUtc(),
        ));
      } catch (_) {}
    }
  }

  void stopTracking() {
    _positionSubscription?.cancel();
    _positionSubscription = null;
    _channel?.sink.close();
    _channel = null;
  }
}
