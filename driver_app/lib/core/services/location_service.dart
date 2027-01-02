import 'dart:async';
import 'dart:io';
import 'dart:math' as math;
import 'dart:ui';
import 'package:flutter/foundation.dart' show kIsWeb, visibleForTesting;
import 'package:flutter/widgets.dart';
import 'package:flutter_background_service/flutter_background_service.dart';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';
import 'package:geolocator/geolocator.dart';
import 'package:uuid/uuid.dart';

import '../config/app_config.dart';
import '../storage/local_database.dart';
import '../utils/logger.dart';
import '../utils/location_payload.dart';

import 'package:activity_recognition_flutter/activity_recognition_flutter.dart'
    as ar;
import 'package:dio/dio.dart';
import '../network/api_endpoints.dart';
import '../storage/secure_storage.dart';

typedef FetchPendingLocations = Future<List<Map<String, dynamic>>> Function({int limit});
typedef MarkLocationIds = Future<void> Function(List<int> ids);
typedef CleanupSyncedLocations = Future<void> Function();
typedef ReadTokenFn = Future<String?> Function();
typedef WriteTokenFn = Future<void> Function(String token);

enum BatchSyncOutcome {
  idle,
  synced,
  skippedBackoff,
  unauthenticated,
  deadLettered,
  retryableFailure,
}

/// Reliable batch uploader with 401 token refresh, 400/422 head-of-line DLQ isolation,
/// and exponential backoff for 429/503/timeouts.
class LocationBatchUploader {
  LocationBatchUploader({
    Dio? dio,
    FetchPendingLocations? fetchPending,
    MarkLocationIds? markSynced,
    MarkLocationIds? markDeadLetter,
    MarkLocationIds? incrementRetry,
    CleanupSyncedLocations? cleanSynced,
    ReadTokenFn? readAccessToken,
    ReadTokenFn? readRefreshToken,
    WriteTokenFn? writeAccessToken,
    WriteTokenFn? writeRefreshToken,
    DateTime Function()? nowProvider,
    Duration baseBackoff = const Duration(seconds: AppConfig.locationSyncIntervalSeconds),
    Duration maxBackoff = const Duration(minutes: 5),
  })  : _dio = dio ??
            Dio(
              BaseOptions(
                baseUrl: AppConfig.apiBaseUrl,
                connectTimeout: const Duration(seconds: 10),
                sendTimeout: const Duration(seconds: 15),
                receiveTimeout: const Duration(seconds: 20),
                headers: {
                  'Content-Type': 'application/json',
                  'Accept': 'application/json',
                },
              ),
            ),
        _fetchPending = fetchPending ?? LocalDatabase.getUnSyncedLocations,
        _markSynced = markSynced ?? LocalDatabase.markLocationsSynced,
        _markDeadLetter = markDeadLetter ?? LocalDatabase.markLocationsDeadLetter,
        _incrementRetry = incrementRetry ?? LocalDatabase.incrementLocationsRetry,
        _cleanSynced = cleanSynced ?? LocalDatabase.cleanSyncedLocations,
        _readAccessToken = readAccessToken ?? SecureStorage.getAccessToken,
        _readRefreshToken = readRefreshToken ?? SecureStorage.getRefreshToken,
        _writeAccessToken = writeAccessToken ?? SecureStorage.setAccessToken,
        _writeRefreshToken = writeRefreshToken ?? SecureStorage.setRefreshToken,
        _now = nowProvider ?? DateTime.now,
        _baseBackoff = baseBackoff,
        _maxBackoff = maxBackoff;

  final Dio _dio;
  final FetchPendingLocations _fetchPending;
  final MarkLocationIds _markSynced;
  final MarkLocationIds _markDeadLetter;
  final MarkLocationIds _incrementRetry;
  final CleanupSyncedLocations _cleanSynced;
  final ReadTokenFn _readAccessToken;
  final ReadTokenFn _readRefreshToken;
  final WriteTokenFn _writeAccessToken;
  final WriteTokenFn _writeRefreshToken;
  final DateTime Function() _now;
  final Duration _baseBackoff;
  final Duration _maxBackoff;

  bool _isSyncing = false;
  int _consecutiveFailures = 0;
  DateTime? _nextAllowedSyncAt;

  @visibleForTesting
  int get consecutiveFailures => _consecutiveFailures;

  @visibleForTesting
  DateTime? get nextAllowedSyncAt => _nextAllowedSyncAt;

  static Map<String, dynamic> serializeLocationRow(Map<String, dynamic> l) {
    final payload = <String, dynamic>{
      'latitude': l['latitude'],
      'longitude': l['longitude'],
      'speed': l['speed'],
      'heading': l['heading'],
      'accuracy': l['accuracy'],
      'altitude': l['altitude'],
      'timestamp': l['timestamp'],
      'device_id': l['device_id'],
      'event_id': l['event_id'],
      'sequence_number': l['sequence_number'],
      'battery_percent': validBatteryPercent(l['battery_percent']),
      'activity_state': l['activity_state'],
    };
    if (l['trip_id'] != null && l['trip_id'].toString().isNotEmpty) {
      payload['trip_id'] = l['trip_id'].toString();
    }
    if (l['vehicle_id'] != null) {
      payload['vehicle_id'] = l['vehicle_id'];
    }
    return payload;
  }

  Future<String?> _refreshAccessToken() async {
    final refreshToken = await _readRefreshToken();
    if (refreshToken == null || refreshToken.isEmpty) {
      return null;
    }
    try {
      final res = await _dio.post(
        ApiEndpoints.refreshToken,
        data: {'refresh_token': refreshToken},
      );
      final data = res.data;
      if (data is Map && data['access_token'] != null) {
        final newAccess = data['access_token'].toString();
        await _writeAccessToken(newAccess);
        if (data['refresh_token'] != null &&
            data['refresh_token'].toString().isNotEmpty) {
          await _writeRefreshToken(data['refresh_token'].toString());
        }
        return newAccess;
      }
      return null;
    } catch (e) {
      AppLogger.warning('Background token refresh failed: $e');
      return null;
    }
  }

  Duration _computeBackoff({Response<dynamic>? response}) {
    final retryAfterHeader = response?.headers.value('retry-after');
    if (retryAfterHeader != null) {
      final seconds = int.tryParse(retryAfterHeader.trim());
      if (seconds != null && seconds > 0) {
        final clamped = math.min(seconds, _maxBackoff.inSeconds);
        return Duration(seconds: clamped);
      }
    }
    final exponent = math.min(_consecutiveFailures - 1, 6);
    final delayMs = _baseBackoff.inMilliseconds * math.pow(2, exponent).toInt();
    return Duration(milliseconds: math.min(delayMs, _maxBackoff.inMilliseconds));
  }

  Future<BatchSyncOutcome> syncNextBatch({bool ignoreBackoff = false}) async {
    if (_isSyncing) return BatchSyncOutcome.idle;
    if (!ignoreBackoff &&
        _nextAllowedSyncAt != null &&
        _now().isBefore(_nextAllowedSyncAt!)) {
      return BatchSyncOutcome.skippedBackoff;
    }

    _isSyncing = true;
    try {
      final locations = await _fetchPending(limit: AppConfig.gpsBatchSize);
      if (locations.isEmpty) {
        _consecutiveFailures = 0;
        _nextAllowedSyncAt = null;
        return BatchSyncOutcome.idle;
      }

      var token = await _readAccessToken();
      if (token == null || token.isEmpty) {
        token = await _refreshAccessToken();
        if (token == null || token.isEmpty) {
          return BatchSyncOutcome.unauthenticated;
        }
      }

      final ids = locations.map((l) => l['id'] as int).toList();
      final body = {
        'locations': locations.map(serializeLocationRow).toList(),
      };

      Future<Response<dynamic>> postWithToken(String bearer) {
        return _dio.post(
          ApiEndpoints.locationBatch,
          data: body,
          options: Options(headers: {'Authorization': 'Bearer $bearer'}),
        );
      }

      Response<dynamic> response;
      try {
        response = await postWithToken(token);
      } on DioException catch (e) {
        if (e.response?.statusCode == 401) {
          final refreshed = await _refreshAccessToken();
          if (refreshed != null && refreshed.isNotEmpty) {
            response = await postWithToken(refreshed);
          } else {
            rethrow;
          }
        } else {
          rethrow;
        }
      }

      if (response.statusCode == 200 || response.statusCode == 201) {
        await _markSynced(ids);
        await _cleanSynced();
        _consecutiveFailures = 0;
        _nextAllowedSyncAt = null;
        return BatchSyncOutcome.synced;
      }
      return BatchSyncOutcome.retryableFailure;
    } on DioException catch (e, stackTrace) {
      final status = e.response?.statusCode;
      final locations = await _fetchPending(limit: AppConfig.gpsBatchSize);
      final ids = locations.map((l) => l['id'] as int).toList();

      // Prevent permanent head-of-line queue blocking on invalid payloads
      if (status == 400 || status == 422) {
        await _markDeadLetter(ids);
        _consecutiveFailures = 0;
        _nextAllowedSyncAt = null;
        AppLogger.warning(
          'Dead-lettered ${ids.length} invalid location rows (HTTP $status) to unblock queue',
        );
        return BatchSyncOutcome.deadLettered;
      }

      await _incrementRetry(ids);
      _consecutiveFailures += 1;
      _nextAllowedSyncAt = _now().add(_computeBackoff(response: e.response));
      AppLogger.error(
        'Background GPS sync deferred (HTTP $status, attempt=$_consecutiveFailures)',
        e,
        stackTrace,
      );
      return BatchSyncOutcome.retryableFailure;
    } catch (error, stackTrace) {
      _consecutiveFailures += 1;
      _nextAllowedSyncAt = _now().add(_computeBackoff());
      AppLogger.error('Background sync failed', error, stackTrace);
      return BatchSyncOutcome.retryableFailure;
    } finally {
      _isSyncing = false;
    }
  }

  /// Drains pending non-dead-letter batches sequentially (used on manual Sync Now).
  Future<int> flushAllPending({int maxBatches = 50}) async {
    var syncedBatches = 0;
    for (var i = 0; i < maxBatches; i++) {
      final outcome = await syncNextBatch(ignoreBackoff: i == 0);
      if (outcome == BatchSyncOutcome.synced ||
          outcome == BatchSyncOutcome.deadLettered) {
        if (outcome == BatchSyncOutcome.synced) syncedBatches++;
        continue;
      }
      break;
    }
    return syncedBatches;
  }
}

@pragma('vm:entry-point')
void onStart(ServiceInstance service) async {
  DartPluginRegistrant.ensureInitialized();
  WidgetsFlutterBinding.ensureInitialized();

  if (service is AndroidServiceInstance) {
    service.on('setAsForeground').listen((event) {
      service.setAsForegroundService();
    });
    service.on('setAsBackground').listen((event) {
      service.setAsBackgroundService();
    });
  }

  service.on('stopService').listen((event) {
    service.stopSelf();
  });

  var activeContext = await SecureStorage.getActiveTripContext();
  String? activeTripId = activeContext.tripId;
  int? activeVehicleId = activeContext.vehicleId;
  var isStillActivity = false;
  DateTime? lastStillRecordedAt;

  service.on('setTripContext').listen((event) {
    if (event != null) {
      final tid = event['trip_id']?.toString();
      activeTripId = (tid != null && tid.isNotEmpty) ? tid : null;
      final vidRaw = event['vehicle_id'];
      activeVehicleId = vidRaw is int ? vidRaw : int.tryParse(vidRaw?.toString() ?? '');
    }
  });

  LocationSettings locationSettings;
  if (!kIsWeb && Platform.isAndroid) {
    locationSettings = AndroidSettings(
      accuracy: LocationAccuracy.high,
      distanceFilter: 10,
      intervalDuration: const Duration(seconds: AppConfig.gpsIntervalSeconds),
    );
  } else if (!kIsWeb && Platform.isIOS) {
    locationSettings = AppleSettings(
      accuracy: LocationAccuracy.high,
      distanceFilter: 10,
      activityType: ActivityType.automotiveNavigation,
      pauseLocationUpdatesAutomatically: false,
      showBackgroundLocationIndicator: true,
    );
  } else {
    locationSettings = const LocationSettings(
      accuracy: LocationAccuracy.high,
      distanceFilter: 10,
    );
  }

  StreamSubscription<Position>? positionStream;
  final deviceId = await SecureStorage.getOrCreateTrackingDeviceId();
  final uploader = LocationBatchUploader();

  void startLocationStream() {
    if (positionStream != null && !positionStream!.isPaused) return;

    if (positionStream != null && positionStream!.isPaused) {
      positionStream!.resume();
      return;
    }

    positionStream =
        Geolocator.getPositionStream(locationSettings: locationSettings).listen(
          (Position position) async {
      try {
              final age = DateTime.now().toUtc().difference(
                position.timestamp.toUtc(),
              );
              if (position.isMocked ||
                  !position.latitude.isFinite ||
                  !position.longitude.isFinite ||
                  !position.accuracy.isFinite ||
                  position.accuracy <= 0 ||
                  position.accuracy > 100 ||
                  position.latitude < -90 ||
                  position.latitude > 90 ||
                  position.longitude < -180 ||
                  position.longitude > 180 ||
                  age < const Duration(minutes: -1) ||
                  age > const Duration(minutes: 5)) {
                AppLogger.warning(
                  'Discarding invalid, mocked, or stale background GPS fix',
                );
                return;
              }

              // Refresh active context if storage changed from foreground isolate
              activeContext = await SecureStorage.getActiveTripContext();
              activeTripId ??= activeContext.tripId;
              activeVehicleId ??= activeContext.vehicleId;

              // When stationary on an active trip, throttle rather than dropping GPS stream
              if (isStillActivity && activeTripId != null) {
                final nowUtc = DateTime.now().toUtc();
                if (lastStillRecordedAt != null &&
                    nowUtc.difference(lastStillRecordedAt!) < const Duration(seconds: 60)) {
                  return;
                }
                lastStillRecordedAt = nowUtc;
              }

        if (service is AndroidServiceInstance) {
          service.setForegroundNotificationInfo(
            title: 'SC1 Driver',
            content:
                'Tracking location: ${position.latitude.toStringAsFixed(4)}, ${position.longitude.toStringAsFixed(4)}',
          );
        }

              final eventId = const Uuid().v4();
        await LocalDatabase.insertLocation({
          'latitude': position.latitude,
          'longitude': position.longitude,
          'speed': position.speed,
          'heading': position.heading,
          'accuracy': position.accuracy,
          'altitude': position.altitude,
          'timestamp': position.timestamp.toUtc().toIso8601String(),
          'device_id': deviceId,
          'event_id': eventId,
          'battery_percent': null,
          'activity_state': isStillActivity ? 'STILL' : 'ACTIVE',
          'trip_id': activeTripId,
          'vehicle_id': activeVehicleId,
        });

              service.invoke('update', {
                'latitude': position.latitude,
                'longitude': position.longitude,
              });
            } catch (error, stackTrace) {
              AppLogger.error(
                'Failed to store location in background',
                error,
                stackTrace,
              );
            }
          },
          onError: (Object error, StackTrace stackTrace) {
            AppLogger.error(
              'Background location stream failed',
              error,
              stackTrace,
            );
          },
        );
  }

  void handleStillActivity() {
    isStillActivity = true;
    // Never pause GPS indefinitely during an active trip; throttle frequency instead.
    if (activeTripId != null) {
      startLocationStream();
      if (service is AndroidServiceInstance) {
        service.setForegroundNotificationInfo(
          title: 'SC1 Driver (Low-Rate)',
          content: 'Active trip stationary. Polling at reduced frequency.',
        );
      }
      return;
    }
    positionStream?.pause();
    if (service is AndroidServiceInstance) {
      service.setForegroundNotificationInfo(
        title: 'SC1 Driver (Paused)',
        content: 'Vehicle stationary. Battery saving mode active.',
      );
    }
  }

  // Initial start
  startLocationStream();

  // Smart Polling based on Activity (mobile only — not supported on web)
  if (!kIsWeb) {
    final activityRecognition = ar.ActivityRecognition().activityStream(
      runForegroundService: false,
    );
    activityRecognition.listen(
      (ar.ActivityEvent activity) {
        if (activity.type == ar.ActivityType.STILL) {
          handleStillActivity();
        } else if (activity.type == ar.ActivityType.IN_VEHICLE ||
            activity.type == ar.ActivityType.ON_BICYCLE ||
            activity.type == ar.ActivityType.ON_FOOT ||
            activity.type == ar.ActivityType.WALKING ||
            activity.type == ar.ActivityType.RUNNING) {
          isStillActivity = false;
          lastStillRecordedAt = null;
          startLocationStream();
        }
      },
      onError: (Object error, StackTrace stackTrace) {
        AppLogger.error('Activity recognition stream failed', error, stackTrace);
      },
    );
  }

  // Background network sync with 401 refresh, DLQ head-of-line skip, and exponential backoff
  Timer.periodic(
    const Duration(seconds: AppConfig.locationSyncIntervalSeconds),
    (_) => uploader.syncNextBatch(),
  );
}

/// Background GPS location tracking service.
class LocationService {
  static final _service = FlutterBackgroundService();
  static bool _isTracking = false;

  /// Initialize location service (check permissions)
  static Future<void> initialize() async {
    if (kIsWeb) return;

    final serviceEnabled = await Geolocator.isLocationServiceEnabled();
    if (!serviceEnabled) {
      AppLogger.warning('Location services are disabled');
    }

    const AndroidNotificationChannel channel = AndroidNotificationChannel(
      'location_service',
      'Location Tracking',
      description: 'Used for background location tracking',
      importance: Importance.high,
    );

    final FlutterLocalNotificationsPlugin flutterLocalNotificationsPlugin =
        FlutterLocalNotificationsPlugin();
    if (!kIsWeb && Platform.isAndroid) {
      await flutterLocalNotificationsPlugin
          .resolvePlatformSpecificImplementation<
            AndroidFlutterLocalNotificationsPlugin
          >()
          ?.createNotificationChannel(channel);
    }

    await _service.configure(
      androidConfiguration: AndroidConfiguration(
        onStart: onStart,
        autoStart: false,
        isForegroundMode: true,
        notificationChannelId: 'location_service',
        initialNotificationTitle: 'SC1 Driver',
        initialNotificationContent: 'Initializing Tracking',
        foregroundServiceNotificationId: 888,
      ),
      iosConfiguration: IosConfiguration(
        autoStart: false,
        onForeground: onStart,
        onBackground: onIosBackground,
      ),
    );
  }

  @pragma('vm:entry-point')
  static Future<bool> onIosBackground(ServiceInstance service) async {
    WidgetsFlutterBinding.ensureInitialized();
    DartPluginRegistrant.ensureInitialized();
    return true;
  }

  /// Start continuous background location tracking
  static Future<bool> startTracking() async {
    if (kIsWeb) return false;
    if (await _service.isRunning()) return true;

    final permission = await Geolocator.checkPermission();
    if (permission == LocationPermission.denied ||
        permission == LocationPermission.deniedForever) {
      AppLogger.warning('Location permission not granted');
      return false;
    }

    await _service.startService();
    _isTracking = true;
    AppLogger.info('Location tracking started in background');
    return true;
  }

  /// Stop location tracking
  static Future<void> stopTracking() async {
    if (kIsWeb) {
      _isTracking = false;
      return;
    }
    _service.invoke('stopService');
    _isTracking = false;
    AppLogger.info('Location tracking stopped');
  }

  /// Update active trip/vehicle context for both persisted isolate lookup and live stream.
  static Future<void> setActiveTripContext({
    String? tripId,
    int? vehicleId,
  }) async {
    await SecureStorage.setActiveTripContext(tripId: tripId, vehicleId: vehicleId);
    if (!kIsWeb && await _service.isRunning()) {
      _service.invoke('setTripContext', {
        'trip_id': tripId,
        'vehicle_id': vehicleId,
      });
    }
  }

  /// Immediately flush queued GPS batches from LocalDatabase (fleetguard_driver.db).
  static Future<int> flushPendingLocations() async {
    if (kIsWeb) return 0;
    final uploader = LocationBatchUploader();
    return await uploader.flushAllPending();
  }

  /// Get current position (one-shot)
  static Future<Position?> getCurrentPosition() async {
    try {
      return await Geolocator.getCurrentPosition(
        desiredAccuracy: LocationAccuracy.high,
      );
    } catch (error, stackTrace) {
      AppLogger.error('Failed to get current position', error, stackTrace);
      return null;
    }
  }

  static bool get isTracking => _isTracking;
}
