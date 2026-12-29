import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:sqflite/sqflite.dart';

import 'package:fleetguard_driver/core/services/location_service.dart';
import 'package:fleetguard_driver/core/storage/local_database.dart';
import 'package:fleetguard_driver/services/sync_service.dart';

class _RecordingAdapter implements HttpClientAdapter {
  _RecordingAdapter(this.handler);

  final Future<ResponseBody> Function(RequestOptions options) handler;

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<List<int>>? requestStream,
    Future<void>? cancelFuture,
  ) =>
      handler(options);

  @override
  void close({bool force = false}) {}
}

class _FakeDatabase implements Database {
  final List<String> executedSql = [];
  final List<Map<String, dynamic>> rawDeletes = [];
  final List<String> existingCols;
  int totalRowCount;

  _FakeDatabase({
    this.existingCols = const ['id', 'latitude', 'longitude', 'timestamp', 'synced'],
    this.totalRowCount = 0,
  });

  @override
  Future<List<Map<String, Object?>>> rawQuery(String sql, [List<Object?>? arguments]) async {
    if (sql.startsWith('PRAGMA table_info')) {
      return existingCols.map((c) => {'name': c}).toList();
    }
    if (sql.contains('COUNT(*)')) {
      return [
        {'cnt': totalRowCount},
      ];
    }
    return [];
  }

  @override
  Future<void> execute(String sql, [List<Object?>? arguments]) async {
    executedSql.add(sql);
  }

  @override
  Future<int> delete(String table, {String? where, List<Object?>? whereArgs}) async {
    executedSql.add('DELETE FROM $table WHERE $where');
    return 1;
  }

  @override
  Future<int> rawDelete(String sql, [List<Object?>? arguments]) async {
    rawDeletes.add({'sql': sql, 'args': arguments});
    return (arguments?.isNotEmpty == true && arguments!.first is int)
        ? arguments.first as int
        : 0;
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

void main() {
  group('LocationBatchUploader', () {
    test('refreshes 401 token, retries batch, persists tokens, and prunes synced rows', () async {
      var accessToken = 'expired-token';
      var refreshToken = 'refresh-123';
      final syncedIds = <int>[];
      var cleaned = false;
      final queue = <Map<String, dynamic>>[
        {
          'id': 11,
          'latitude': 28.6139,
          'longitude': 77.2090,
          'speed': 12.5,
          'heading': 90.0,
          'accuracy': 5.0,
          'altitude': 210.0,
          'timestamp': '2026-12-26T10:00:00.000Z',
          'device_id': 'dev-1',
          'event_id': 'evt-1',
          'sequence_number': 11,
          'battery_percent': 82,
          'activity_state': 'ACTIVE',
          'trip_id': 'TRP-101',
          'vehicle_id': 7,
        }
      ];

      final dio = Dio(BaseOptions(baseUrl: 'https://api.example.com'));
      final seenAuthHeaders = <String>[];
      final postedPayloads = <dynamic>[];
      dio.httpClientAdapter = _RecordingAdapter((options) async {
        if (options.path.contains('/refresh-token')) {
          return ResponseBody.fromString(
            '{"access_token":"fresh-token","refresh_token":"refresh-456"}',
            200,
            headers: {
              Headers.contentTypeHeader: ['application/json']
            },
          );
        }
        seenAuthHeaders.add(options.headers['Authorization']?.toString() ?? '');
        postedPayloads.add(options.data);
        if (options.headers['Authorization'] == 'Bearer expired-token') {
          return ResponseBody.fromString(
            '{"detail":"Token expired"}',
            401,
            headers: {
              Headers.contentTypeHeader: ['application/json']
            },
          );
        }
        return ResponseBody.fromString(
          '{"locations_added":1}',
          201,
          headers: {
            Headers.contentTypeHeader: ['application/json']
          },
        );
      });

      final uploader = LocationBatchUploader(
        dio: dio,
        fetchPending: ({int limit = 20}) async => List.from(queue),
        markSynced: (ids) async {
          syncedIds.addAll(ids);
          queue.clear();
        },
        markDeadLetter: (_) async {},
        incrementRetry: (_) async {},
        cleanSynced: () async {
          cleaned = true;
        },
        readAccessToken: () async => accessToken,
        readRefreshToken: () async => refreshToken,
        writeAccessToken: (t) async => accessToken = t,
        writeRefreshToken: (t) async => refreshToken = t,
      );

      final outcome = await uploader.syncNextBatch();

      expect(outcome, BatchSyncOutcome.synced);
      expect(seenAuthHeaders, ['Bearer expired-token', 'Bearer fresh-token']);
      expect(accessToken, 'fresh-token');
      expect(refreshToken, 'refresh-456');
      expect(syncedIds, [11]);
      expect(cleaned, isTrue);
      final firstLoc = (postedPayloads.last['locations'] as List).first as Map;
      expect(firstLoc['trip_id'], 'TRP-101');
      expect(firstLoc['vehicle_id'], 7);
    });

    test('dead-letters 422 batch to prevent head-of-line queue blocking', () async {
      final queue = <Map<String, dynamic>>[
        {
          'id': 1,
          'latitude': 999.0,
          'longitude': 77.0,
          'timestamp': '2026-12-26T10:00:00.000Z',
        },
        {
          'id': 2,
          'latitude': 28.6139,
          'longitude': 77.2090,
          'timestamp': '2026-12-26T10:01:00.000Z',
          'trip_id': 'TRP-102',
          'vehicle_id': 9,
        },
      ];
      final deadLettered = <int>[];
      final synced = <int>[];

      final dio = Dio(BaseOptions(baseUrl: 'https://api.example.com'));
      dio.httpClientAdapter = _RecordingAdapter((options) async {
        final locs = options.data['locations'] as List;
        if ((locs.first['latitude'] as num) > 90) {
          return ResponseBody.fromString(
            '{"detail":"Validation failed"}',
            422,
            headers: {
              Headers.contentTypeHeader: ['application/json']
            },
          );
        }
        return ResponseBody.fromString(
          '{"locations_added":1}',
          201,
          headers: {
            Headers.contentTypeHeader: ['application/json']
          },
        );
      });

      final uploader = LocationBatchUploader(
        dio: dio,
        fetchPending: ({int limit = 20}) async =>
            queue.isEmpty ? [] : [queue.first],
        markSynced: (ids) async {
          synced.addAll(ids);
          queue.removeWhere((r) => ids.contains(r['id']));
        },
        markDeadLetter: (ids) async {
          deadLettered.addAll(ids);
          queue.removeWhere((r) => ids.contains(r['id']));
        },
        incrementRetry: (_) async {},
        cleanSynced: () async {},
        readAccessToken: () async => 'valid-token',
        readRefreshToken: () async => 'refresh-token',
        writeAccessToken: (_) async {},
        writeRefreshToken: (_) async {},
      );

      final firstOutcome = await uploader.syncNextBatch();
      expect(firstOutcome, BatchSyncOutcome.deadLettered);
      expect(deadLettered, [1]);

      final secondOutcome = await uploader.syncNextBatch();
      expect(secondOutcome, BatchSyncOutcome.synced);
      expect(synced, [2]);
      expect(queue, isEmpty);
    });

    test('applies exponential backoff on 503 / 429 and skips ticks during cooldown', () async {
      var now = DateTime.utc(2026, 12, 26, 10, 0, 0);
      final retryIncrements = <int>[];
      final queue = [
        {
          'id': 5,
          'latitude': 28.6139,
          'longitude': 77.2090,
          'timestamp': '2026-12-26T10:00:00.000Z',
        },
      ];

      final dio = Dio(BaseOptions(baseUrl: 'https://api.example.com'));
      dio.httpClientAdapter = _RecordingAdapter((_) async {
        return ResponseBody.fromString(
          '{"detail":"Service Unavailable"}',
          503,
          headers: {
            Headers.contentTypeHeader: ['application/json']
          },
        );
      });

      final uploader = LocationBatchUploader(
        dio: dio,
        fetchPending: ({int limit = 20}) async => queue,
        markSynced: (_) async {},
        markDeadLetter: (_) async {},
        incrementRetry: (ids) async => retryIncrements.addAll(ids),
        cleanSynced: () async {},
        readAccessToken: () async => 'valid-token',
        readRefreshToken: () async => 'refresh-token',
        writeAccessToken: (_) async {},
        writeRefreshToken: (_) async {},
        nowProvider: () => now,
        baseBackoff: const Duration(seconds: 30),
      );

      final first = await uploader.syncNextBatch();
      expect(first, BatchSyncOutcome.retryableFailure);
      expect(retryIncrements, [5]);
      expect(uploader.consecutiveFailures, 1);

      now = now.add(const Duration(seconds: 10));
      final duringCooldown = await uploader.syncNextBatch();
      expect(duringCooldown, BatchSyncOutcome.skippedBackoff);

      now = now.add(const Duration(seconds: 25));
      final second = await uploader.syncNextBatch();
      expect(second, BatchSyncOutcome.retryableFailure);
      expect(uploader.consecutiveFailures, 2);
      expect(
        uploader.nextAllowedSyncAt,
        now.add(const Duration(seconds: 60)),
      );
    });
  });

  group('LocalDatabase schema upgrade & queue pruning', () {
    test('upgradeSchema v1 -> v3 adds v2 & v3 columns idempotently', () async {
      final fakeDb = _FakeDatabase(
        existingCols: ['id', 'latitude', 'longitude', 'timestamp', 'synced'],
      );
      await LocalDatabase.upgradeSchema(fakeDb, 1, 3);

      expect(fakeDb.executedSql, contains('ALTER TABLE location_queue ADD COLUMN altitude REAL'));
      expect(fakeDb.executedSql, contains('ALTER TABLE location_queue ADD COLUMN trip_id TEXT'));
      expect(fakeDb.executedSql, contains('ALTER TABLE location_queue ADD COLUMN vehicle_id INTEGER'));
      expect(fakeDb.executedSql, contains('ALTER TABLE location_queue ADD COLUMN retry_count INTEGER DEFAULT 0'));
      expect(
        fakeDb.executedSql,
        contains("ALTER TABLE location_queue ADD COLUMN status TEXT DEFAULT 'PENDING'"),
      );
    });

    test('enforceQueueLimit deletes synced rows and trims excess oldest rows', () async {
      final fakeDb = _FakeDatabase(totalRowCount: 1025);
      LocalDatabase.setTestDatabase(fakeDb);
      try {
        await LocalDatabase.enforceQueueLimit(maxQueueSize: 1000);
        expect(
          fakeDb.executedSql.any((s) => s.contains('DELETE FROM location_queue WHERE synced = 1')),
          isTrue,
        );
        expect(fakeDb.rawDeletes.length, 1);
        expect(fakeDb.rawDeletes.first['args'], [25]);
      } finally {
        LocalDatabase.setTestDatabase(null);
      }
    });
  });

  group('WorkManager background sync signaling', () {
    test('runBackgroundSyncTask returns false when sync fails so WorkManager backs off', () async {
      final ok = await runBackgroundSyncTask(
        syncRunner: () async => throw Exception('503 Unavailable'),
      );
      expect(ok, isFalse);

      final success = await runBackgroundSyncTask(syncRunner: () async {});
      expect(success, isTrue);
    });
  });
}
