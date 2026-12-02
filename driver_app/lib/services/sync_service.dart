import 'dart:convert';
import 'package:sqflite/sqflite.dart';
import 'package:path/path.dart';
import 'package:workmanager/workmanager.dart';
import 'package:fleetguard_driver/models/offline_record.dart';
import 'package:dio/dio.dart';
import '../core/config/app_config.dart';
import '../core/storage/secure_storage.dart';
import '../core/utils/logger.dart';

@pragma('vm:entry-point')
void callbackDispatcher() {
  Workmanager().executeTask((task, inputData) async {
    try {
      final syncService = await SyncService.init();
      await syncService.syncPendingRecords();
      return Future.value(true);
    } catch (err) {
      AppLogger.error('WorkManager background sync failed: $err');
      return Future.value(false);
    }
  });
}

class SyncService {
  final Database db;
  final Dio dio;

  SyncService(this.db)
      : dio = Dio(
          BaseOptions(
            baseUrl: AppConfig.apiBaseUrl,
            connectTimeout: const Duration(seconds: 30),
            receiveTimeout: const Duration(seconds: 45),
            headers: {
              'Content-Type': 'application/json',
              'Accept': 'application/json',
            },
          ),
        );

  static Future<SyncService> init() async {
    final dbPath = await getDatabasesPath();
    final db = await openDatabase(
      join(dbPath, 'fleetguard_offline.db'),
      version: 2,
      onCreate: (db, version) async {
        await db.execute('''
          CREATE TABLE offline_pods (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tripId TEXT NOT NULL,
            base64Image TEXT NOT NULL,
            notes TEXT NOT NULL,
            isSynced INTEGER NOT NULL DEFAULT 0,
            createdAt TEXT NOT NULL
          )
        ''');
        await db.execute('''
          CREATE TABLE offline_expenses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            amount REAL NOT NULL,
            category TEXT NOT NULL,
            description TEXT NOT NULL,
            base64ReceiptImage TEXT NOT NULL,
            payloadJson TEXT NOT NULL DEFAULT '',
            idempotencyKey TEXT NOT NULL DEFAULT '',
            isSynced INTEGER NOT NULL DEFAULT 0,
            createdAt TEXT NOT NULL
          )
        ''');
        await db.execute('''
          CREATE TABLE offline_locations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            latitude REAL NOT NULL,
            longitude REAL NOT NULL,
            speed REAL NOT NULL,
            heading REAL NOT NULL,
            isSynced INTEGER NOT NULL DEFAULT 0,
            timestamp TEXT NOT NULL
          )
        ''');
      },
      onUpgrade: (db, oldVersion, newVersion) async {
        if (oldVersion < 2) {
          try {
            await db.execute("ALTER TABLE offline_expenses ADD COLUMN payloadJson TEXT NOT NULL DEFAULT ''");
          } catch (_) {}
          try {
            await db.execute("ALTER TABLE offline_expenses ADD COLUMN idempotencyKey TEXT NOT NULL DEFAULT ''");
          } catch (_) {}
        }
      },
    );
    return SyncService(db);
  }

  static void initializeWorkManager() {
    Workmanager().initialize(
      callbackDispatcher,
      isInDebugMode: false,
    );
    Workmanager().registerPeriodicTask(
      "1",
      "syncOfflineRecords",
      frequency: const Duration(minutes: 15),
      constraints: Constraints(
        networkType: NetworkType.connected,
      ),
    );
  }

  // --- PODs ---

  Future<void> savePod(OfflinePOD pod) async {
    await db.insert('offline_pods', pod.toMap());
  }

  Future<List<OfflinePOD>> getPendingPods() async {
    final rows = await db.query('offline_pods', where: 'isSynced = 0');
    return rows.map(OfflinePOD.fromMap).toList();
  }

  Future<void> markPodSynced(int id) async {
    await db.update('offline_pods', {'isSynced': 1}, where: 'id = ?', whereArgs: [id]);
  }

  // --- Expenses ---

  Future<void> saveExpense(OfflineExpense expense) async {
    await db.insert('offline_expenses', expense.toMap());
  }

  Future<List<OfflineExpense>> getPendingExpenses() async {
    final rows = await db.query('offline_expenses', where: 'isSynced = 0');
    return rows.map(OfflineExpense.fromMap).toList();
  }

  Future<void> markExpenseSynced(int id) async {
    await db.update('offline_expenses', {'isSynced': 1}, where: 'id = ?', whereArgs: [id]);
  }

  // --- Locations ---

  Future<void> saveLocation(OfflineLocation location) async {
    await db.insert('offline_locations', location.toMap());
  }

  Future<List<OfflineLocation>> getPendingLocations() async {
    final rows = await db.query('offline_locations', where: 'isSynced = 0');
    return rows.map(OfflineLocation.fromMap).toList();
  }

  Future<void> markLocationSynced(int id) async {
    await db.update('offline_locations', {'isSynced': 1}, where: 'id = ?', whereArgs: [id]);
  }

  // --- Sync Orchestration ---

  Future<void> syncPendingRecords() async {
    final token = await SecureStorage.getAccessToken();
    if (token != null) {
      dio.options.headers['Authorization'] = 'Bearer $token';
    }

    await _syncLocations();
    await _syncPODs();
    await _syncExpenses();
  }

  Future<void> _syncLocations() async {
    final pendingLocations = await getPendingLocations();
    if (pendingLocations.isEmpty) return;

    for (final loc in pendingLocations) {
      try {
        await dio.post('/api/v1/driver-app/telemetry/location', data: {
          'latitude': loc.latitude,
          'longitude': loc.longitude,
          'speed': loc.speed,
          'heading': loc.heading,
          'timestamp': loc.timestamp.toIso8601String(),
        });
        if (loc.id != null) await markLocationSynced(loc.id!);
      } catch (e) {
        AppLogger.warning('Failed to sync location ${loc.id}: $e');
      }
    }
  }

  Future<void> _syncPODs() async {
    final pendingPODs = await getPendingPods();
    if (pendingPODs.isEmpty) return;

    for (final pod in pendingPODs) {
      try {
        await dio.post('/api/v1/driver-app/trips/${pod.tripId}/pod', data: {
          'base64_image': pod.base64Image,
          'notes': pod.notes,
          'created_at': pod.createdAt.toIso8601String(),
        });
        if (pod.id != null) await markPodSynced(pod.id!);
      } catch (e) {
        AppLogger.warning('Failed to sync POD ${pod.id}: $e');
      }
    }
  }

  Future<void> _syncExpenses() async {
    final pendingExpenses = await getPendingExpenses();
    if (pendingExpenses.isEmpty) return;

    for (final expense in pendingExpenses) {
      if (expense.id == null) continue;
      try {
        Map<String, dynamic> payload;
        if (expense.payloadJson != null && expense.payloadJson!.isNotEmpty) {
          payload = Map<String, dynamic>.from(jsonDecode(expense.payloadJson!) as Map);
        } else {
          payload = <String, dynamic>{
            'category': expense.category.toUpperCase(),
            'amount': expense.amount,
            'description': expense.description,
            'title': expense.description.isNotEmpty ? expense.description : 'Expense - ${expense.category}',
          };
          if (expense.base64ReceiptImage.isNotEmpty) {
            payload['receipt_reference'] = expense.base64ReceiptImage.startsWith('http')
                ? expense.base64ReceiptImage
                : 'data:image/jpeg;base64,${expense.base64ReceiptImage}';
          }
        }
        if (expense.idempotencyKey != null && expense.idempotencyKey!.isNotEmpty) {
          payload['idempotency_key'] = expense.idempotencyKey;
        }

        final response = await dio.post('/api/v1/driver-app/expenses', data: payload);
        if (response.statusCode == 200 || response.statusCode == 201) {
          await markExpenseSynced(expense.id!);
          AppLogger.info('Successfully synced offline expense #${expense.id}');
        }
      } on DioException catch (dioErr) {
        // If already created or validation error, don't get stuck forever
        if (dioErr.response?.statusCode == 409) {
          await markExpenseSynced(expense.id!);
        } else {
          AppLogger.warning('Failed to sync expense #${expense.id}: ${dioErr.message}');
        }
      } catch (e) {
        AppLogger.warning('Unexpected error syncing expense #${expense.id}: $e');
      }
    }
  }
}
