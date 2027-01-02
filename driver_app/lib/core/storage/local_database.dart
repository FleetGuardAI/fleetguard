import 'dart:convert';
import 'package:flutter/foundation.dart' show kIsWeb, visibleForTesting;
import 'package:path/path.dart';
import 'package:sqflite/sqflite.dart';

import '../config/app_config.dart';
import '../utils/logger.dart';

/// Local SQLite database for offline data persistence.
/// Stores GPS locations, expenses, inspections, and sync queue items.
class LocalDatabase {
  static Database? _database;

  static Future<Database> get database async {
    if (_testDatabase != null) return _testDatabase!;
    _database ??= await _initDatabase();
    return _database!;
  }

  static Database? _testDatabase;

  @visibleForTesting
  static void setTestDatabase(Database? db) {
    _testDatabase = db;
  }

  static Future<Database> _initDatabase() async {
    final dbPath = await getDatabasesPath();
    final path = join(dbPath, 'fleetguard_driver.db');

    AppLogger.info('Initializing local database at $path');

    return await openDatabase(
      path,
      version: 3,
      onCreate: _createTables,
      onUpgrade: _onUpgrade,
    );
  }

  static Future<void> _createTables(Database db, int version) async {
    // GPS location queue (offline buffering)
    await db.execute('''
      CREATE TABLE location_queue (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        latitude REAL NOT NULL,
        longitude REAL NOT NULL,
        speed REAL,
        heading REAL,
        accuracy REAL,
        altitude REAL,
        timestamp TEXT NOT NULL,
        device_id TEXT,
        event_id TEXT,
        sequence_number INTEGER,
        battery_percent INTEGER,
        activity_state TEXT,
        trip_id TEXT,
        vehicle_id INTEGER,
        retry_count INTEGER DEFAULT 0,
        status TEXT DEFAULT 'PENDING',
        synced INTEGER DEFAULT 0,
        created_at TEXT DEFAULT (datetime('now'))
      )
    ''');

    // Offline sync queue (generic)
    await db.execute('''
      CREATE TABLE sync_queue (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        entity_type TEXT NOT NULL,
        action TEXT NOT NULL,
        endpoint TEXT NOT NULL,
        payload TEXT NOT NULL,
        file_paths TEXT,
        retry_count INTEGER DEFAULT 0,
        max_retries INTEGER DEFAULT 5,
        status TEXT DEFAULT 'PENDING',
        error_message TEXT,
        created_at TEXT DEFAULT (datetime('now')),
        last_attempt_at TEXT
      )
    ''');

    // Cached trips
    await db.execute('''
      CREATE TABLE cached_trips (
        id INTEGER PRIMARY KEY,
        data TEXT NOT NULL,
        updated_at TEXT DEFAULT (datetime('now'))
      )
    ''');

    // Cached vehicle info
    await db.execute('''
      CREATE TABLE cached_vehicle (
        id INTEGER PRIMARY KEY,
        data TEXT NOT NULL,
        updated_at TEXT DEFAULT (datetime('now'))
      )
    ''');

    // Cached documents (file paths)
    await db.execute('''
      CREATE TABLE cached_documents (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        doc_type TEXT NOT NULL,
        local_path TEXT NOT NULL,
        remote_url TEXT,
        updated_at TEXT DEFAULT (datetime('now'))
      )
    ''');

    // Driver profile cache
    await db.execute('''
      CREATE TABLE driver_profile_cache (
        id INTEGER PRIMARY KEY DEFAULT 1,
        data TEXT NOT NULL,
        updated_at TEXT DEFAULT (datetime('now'))
      )
    ''');

    // Notifications cache
    await db.execute('''
      CREATE TABLE notifications (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        body TEXT NOT NULL,
        type TEXT NOT NULL,
        data TEXT,
        read INTEGER DEFAULT 0,
        created_at TEXT DEFAULT (datetime('now'))
      )
    ''');

    AppLogger.info('Local database tables created');
  }

  static Future<void> _addColumnIfMissing(
    Database db,
    String table,
    String column,
    String definition,
  ) async {
    final cols = await db.rawQuery('PRAGMA table_info($table)');
    final exists = cols.any((c) => c['name']?.toString() == column);
    if (!exists) {
      await db.execute('ALTER TABLE $table ADD COLUMN $column $definition');
    }
  }

  @visibleForTesting
  static Future<void> upgradeSchema(
    Database db,
    int oldVersion,
    int newVersion,
  ) =>
      _onUpgrade(db, oldVersion, newVersion);

  static Future<void> _onUpgrade(
    Database db,
    int oldVersion,
    int newVersion,
  ) async {
    if (oldVersion < 2) {
      await _addColumnIfMissing(db, 'location_queue', 'altitude', 'REAL');
      await _addColumnIfMissing(db, 'location_queue', 'device_id', 'TEXT');
      await _addColumnIfMissing(db, 'location_queue', 'event_id', 'TEXT');
      await _addColumnIfMissing(
        db,
        'location_queue',
        'sequence_number',
        'INTEGER',
      );
    }
    if (oldVersion < 3) {
      await _addColumnIfMissing(db, 'location_queue', 'trip_id', 'TEXT');
      await _addColumnIfMissing(db, 'location_queue', 'vehicle_id', 'INTEGER');
      await _addColumnIfMissing(
        db,
        'location_queue',
        'retry_count',
        'INTEGER DEFAULT 0',
      );
      await _addColumnIfMissing(
        db,
        'location_queue',
        'status',
        "TEXT DEFAULT 'PENDING'",
      );
    }
    AppLogger.info('Database upgrade from v$oldVersion to v$newVersion');
  }

  // --- Location Queue Operations ---

  static Future<int> insertLocation(
    Map<String, dynamic> location, {
    int maxQueueSize = AppConfig.maxOfflineQueueSize,
  }) async {
    if (kIsWeb) return -1;
    final db = await database;
    final row = Map<String, dynamic>.from(location);
    row.putIfAbsent('status', () => 'PENDING');
    row.putIfAbsent('retry_count', () => 0);

    final id = await db.insert('location_queue', row);
    await db.update(
      'location_queue',
      {'sequence_number': id},
      where: 'id = ?',
      whereArgs: [id],
    );
    await enforceQueueLimit(maxQueueSize: maxQueueSize);
    return id;
  }

  static Future<void> enforceQueueLimit({
    int maxQueueSize = AppConfig.maxOfflineQueueSize,
  }) async {
    if (kIsWeb) return;
    final db = await database;
    // Remove synced rows first so active unsynced history isn't evicted unnecessarily
    await db.delete('location_queue', where: 'synced = 1');

    final countRes = await db.rawQuery(
      'SELECT COUNT(*) AS cnt FROM location_queue',
    );
    final totalCount =
        (countRes.isNotEmpty ? (countRes.first['cnt'] as num?)?.toInt() : 0) ??
        0;
    final excess = totalCount - maxQueueSize;
    if (excess > 0) {
      await db.rawDelete(
        '''
        DELETE FROM location_queue
        WHERE id IN (
          SELECT id FROM location_queue
          ORDER BY CASE WHEN status = 'DEAD_LETTER' THEN 0 ELSE 1 END ASC, id ASC
          LIMIT ?
        )
        ''',
        [excess],
      );
    }
  }

  static Future<List<Map<String, dynamic>>> getUnSyncedLocations({
    int limit = 50,
  }) async {
    if (kIsWeb) return [];
    final db = await database;
    return await db.query(
      'location_queue',
      where: "synced = 0 AND (status IS NULL OR status = 'PENDING')",
      orderBy: 'id ASC',
      limit: limit,
    );
  }

  static Future<void> markLocationsSynced(List<int> ids) async {
    if (kIsWeb || ids.isEmpty) return;
    final db = await database;
    final batch = db.batch();
    for (final id in ids) {
      batch.update(
        'location_queue',
        {'synced': 1, 'status': 'SYNCED'},
        where: 'id = ?',
        whereArgs: [id],
      );
    }
    await batch.commit(noResult: true);
  }

  static Future<void> markLocationsDeadLetter(List<int> ids) async {
    if (kIsWeb || ids.isEmpty) return;
    final db = await database;
    final batch = db.batch();
    for (final id in ids) {
      batch.update(
        'location_queue',
        {'synced': 1, 'status': 'DEAD_LETTER'},
        where: 'id = ?',
        whereArgs: [id],
      );
    }
    await batch.commit(noResult: true);
  }

  static Future<void> incrementLocationsRetry(List<int> ids) async {
    if (kIsWeb || ids.isEmpty) return;
    final db = await database;
    final batch = db.batch();
    for (final id in ids) {
      batch.rawUpdate(
        'UPDATE location_queue SET retry_count = COALESCE(retry_count, 0) + 1 WHERE id = ?',
        [id],
      );
    }
    await batch.commit(noResult: true);
  }

  static Future<void> cleanSyncedLocations() async {
    if (kIsWeb) return;
    final db = await database;
    await db.delete(
      'location_queue',
      where: "synced = 1 AND (status IS NULL OR status != 'DEAD_LETTER')",
    );
  }

  // --- Sync Queue Operations ---

  static Future<int> addToSyncQueue({
    required String entityType,
    required String action,
    required String endpoint,
    required Map<String, dynamic> payload,
    List<String>? filePaths,
  }) async {
    if (kIsWeb) return -1;
    final db = await database;
    return await db.insert('sync_queue', {
      'entity_type': entityType,
      'action': action,
      'endpoint': endpoint,
      'payload': jsonEncode(payload),
      'file_paths': filePaths != null ? jsonEncode(filePaths) : null,
    });
  }

  static Future<List<Map<String, dynamic>>> getPendingSyncItems({
    int limit = 20,
  }) async {
    if (kIsWeb) return [];
    final db = await database;
    return await db.query(
      'sync_queue',
      where: 'status = ? AND retry_count < max_retries',
      whereArgs: ['PENDING'],
      orderBy: 'created_at ASC',
      limit: limit,
    );
  }

  static Future<void> markSyncItemCompleted(int id) async {
    if (kIsWeb) return;
    final db = await database;
    await db.update(
      'sync_queue',
      {'status': 'COMPLETED'},
      where: 'id = ?',
      whereArgs: [id],
    );
  }

  static Future<void> markSyncItemFailed(int id, String error) async {
    if (kIsWeb) return;
    final db = await database;
    await db.rawUpdate(
      '''
      UPDATE sync_queue 
      SET retry_count = retry_count + 1,
          error_message = ?,
          last_attempt_at = datetime('now'),
          status = CASE WHEN retry_count + 1 >= max_retries THEN 'FAILED' ELSE 'PENDING' END
      WHERE id = ?
    ''',
      [error, id],
    );
  }

  // --- Cache Operations ---

  static Future<void> cacheTrips(List<Map<String, dynamic>> trips) async {
    if (kIsWeb) return;
    final db = await database;
    final batch = db.batch();
    batch.delete('cached_trips');
    for (final trip in trips) {
      batch.insert('cached_trips', {
        'id': trip['id'],
        'data': jsonEncode(trip),
      });
    }
    await batch.commit(noResult: true);
  }

  static Future<List<Map<String, dynamic>>> getCachedTrips() async {
    if (kIsWeb) return [];
    final db = await database;
    final rows = await db.query('cached_trips');
    return rows
        .map((r) => jsonDecode(r['data'] as String) as Map<String, dynamic>)
        .toList();
  }

  static Future<void> cacheDriverProfile(Map<String, dynamic> profile) async {
    if (kIsWeb) return;
    final db = await database;
    await db.insert('driver_profile_cache', {
      'id': 1,
      'data': jsonEncode(profile),
    }, conflictAlgorithm: ConflictAlgorithm.replace);
  }

  static Future<Map<String, dynamic>?> getCachedDriverProfile() async {
    if (kIsWeb) return null;
    final db = await database;
    final rows = await db.query('driver_profile_cache', where: 'id = 1');
    if (rows.isEmpty) return null;
    return jsonDecode(rows.first['data'] as String) as Map<String, dynamic>;
  }

  // --- Notifications ---

  static Future<int> insertNotification({
    required String title,
    required String body,
    required String type,
    Map<String, dynamic>? data,
  }) async {
    if (kIsWeb) return -1;
    final db = await database;
    return await db.insert('notifications', {
      'title': title,
      'body': body,
      'type': type,
      'data': data != null ? jsonEncode(data) : null,
    });
  }

  static Future<List<Map<String, dynamic>>> getNotifications({
    int limit = 50,
  }) async {
    if (kIsWeb) return [];
    final db = await database;
    return await db.query(
      'notifications',
      orderBy: 'created_at DESC',
      limit: limit,
    );
  }

  static Future<int> getUnreadNotificationCount() async {
    if (kIsWeb) return 0;
    final db = await database;
    final result = await db.rawQuery(
      'SELECT COUNT(*) as count FROM notifications WHERE read = 0',
    );
    return result.first['count'] as int;
  }

  static Future<void> markNotificationRead(int id) async {
    if (kIsWeb) return;
    final db = await database;
    await db.update(
      'notifications',
      {'read': 1},
      where: 'id = ?',
      whereArgs: [id],
    );
  }

  // --- Reset ---
  static Future<void> clearAll() async {
    if (kIsWeb) return;
    final db = await database;
    final batch = db.batch();
    batch.delete('location_queue');
    batch.delete('sync_queue');
    batch.delete('cached_trips');
    batch.delete('cached_vehicle');
    batch.delete('cached_documents');
    batch.delete('driver_profile_cache');
    batch.delete('notifications');
    await batch.commit(noResult: true);
    AppLogger.info('Local database cleared for logout');
  }
}
