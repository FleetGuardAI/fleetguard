import 'dart:convert';
import 'dart:io';
import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:path/path.dart';
import 'package:sqflite/sqflite.dart';
import 'package:workmanager/workmanager.dart';
import 'package:fleetguard_driver/models/offline_record.dart';
import '../core/config/app_config.dart';
import '../core/services/location_service.dart';
import '../core/storage/secure_storage.dart';
import '../core/utils/logger.dart';

/// Exposed for WorkManager tests to verify retryable failure signaling.
Future<bool> runBackgroundSyncTask({
  Future<void> Function()? syncRunner,
}) async {
  try {
    if (syncRunner != null) {
      await syncRunner();
    } else {
      await LocationService.flushPendingLocations();
      final syncService = await SyncService.init();
      await syncService.syncPendingRecords();
    }
    return true;
  } catch (err) {
    AppLogger.error('WorkManager background sync failed: $err');
    return false;
  }
}

@pragma('vm:entry-point')
void callbackDispatcher() {
  Workmanager().executeTask((task, inputData) async {
    return await runBackgroundSyncTask();
  });
}

class SyncService {
  SyncService(this.db)
      : dio = Dio(
          BaseOptions(
            baseUrl: AppConfig.apiBaseUrl,
            connectTimeout: const Duration(seconds: 45),
            receiveTimeout: const Duration(seconds: 45),
            headers: {
              'Content-Type': 'application/json',
              'Accept': 'application/json',
            },
          ),
        );

  final Database db;
  final Dio dio;

  static Future<SyncService> init() async {
    if (kIsWeb) {
      throw UnsupportedError('SQLite offline sync is not supported on web.');
    }
    final dbPath = await getDatabasesPath();
    final db = await openDatabase(
      join(dbPath, 'fleetguard_offline.db'),
      version: 3,
      onCreate: (db, version) async {
        await db.execute('''
          CREATE TABLE offline_pods (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tripId TEXT NOT NULL,
            base64Image TEXT NOT NULL,
            signatureBase64 TEXT NOT NULL DEFAULT '',
            receiverName TEXT NOT NULL DEFAULT '',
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
        if (oldVersion < 3) {
          try {
            await db.execute("ALTER TABLE offline_pods ADD COLUMN signatureBase64 TEXT NOT NULL DEFAULT ''");
          } catch (_) {}
          try {
            await db.execute("ALTER TABLE offline_pods ADD COLUMN receiverName TEXT NOT NULL DEFAULT ''");
          } catch (_) {}
        }
      },
    );
    return SyncService(db);
  }

  static void initializeWorkManager() {
    if (kIsWeb) return;
    Workmanager().initialize(callbackDispatcher);
    Workmanager().registerPeriodicTask(
      '1',
      'syncOfflineRecords',
      frequency: const Duration(minutes: 15),
      constraints: Constraints(networkType: NetworkType.connected),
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

  // --- Locations (Deprecated: use LocalDatabase + LocationService) ---

  @Deprecated('Use LocalDatabase and LocationService instead')
  Future<void> saveLocation(OfflineLocation location) async {
    await db.insert('offline_locations', location.toMap());
  }

  @Deprecated('Use LocalDatabase and LocationService instead')
  Future<List<OfflineLocation>> getPendingLocations() async {
    final rows = await db.query('offline_locations', where: 'isSynced = 0');
    return rows.map(OfflineLocation.fromMap).toList();
  }

  @Deprecated('Use LocalDatabase and LocationService instead')
  Future<void> markLocationSynced(int id) async {
    await db.update('offline_locations', {'isSynced': 1}, where: 'id = ?', whereArgs: [id]);
  }

  // --- Sync Orchestration ---

  Future<void> syncPendingRecords() async {
    final token = await SecureStorage.getAccessToken();
    if (token == null || token.isEmpty) return;
    dio.options.headers['Authorization'] = 'Bearer $token';

    final hadLocationFailure = await _syncLocations();
    final hadPodFailure = await _syncPODs();
    final hadExpenseFailure = await _syncExpenses();
    if (hadLocationFailure || hadPodFailure || hadExpenseFailure) {
      throw Exception('One or more offline sync batches failed');
    }
  }

  Future<bool> _syncLocations() async {
    final pendingLocations = await getPendingLocations();
    if (pendingLocations.isEmpty) return false;

    try {
      final batchPayload = pendingLocations
          .map((loc) => {
                'latitude': loc.latitude,
                'longitude': loc.longitude,
                'speed': loc.speed,
                'heading': loc.heading,
                'timestamp': loc.timestamp.toUtc().toIso8601String(),
                'source': 'PHONE_GPS',
              })
          .toList();

      final res = await dio.post('/api/v1/driver-app/location/batch', data: {'locations': batchPayload});
      if (res.statusCode == 200 || res.statusCode == 201) {
        for (final loc in pendingLocations) {
          if (loc.id != null) await markLocationSynced(loc.id!);
        }
        return false;
      }
      return true;
    } catch (e) {
      AppLogger.warning('Failed to sync location batch: $e');
      return true;
    }
  }

  Future<String?> _uploadBase64File(String base64Raw, String filename, String endpoint, Map<String, dynamic> extraFields) async {
    final cleanB64 = base64Raw.contains(',') ? base64Raw.split(',').last : base64Raw;
    final bytes = base64Decode(cleanB64);
    final tmpFile = File('${Directory.systemTemp.path}/$filename');
    await tmpFile.writeAsBytes(bytes);
    try {
      final formData = FormData.fromMap({
        'file': await MultipartFile.fromFile(tmpFile.path, filename: filename),
        ...extraFields,
      });
      final res = await dio.post(endpoint, data: formData);
      if (res.data is Map) {
        return (res.data['raw_path'] ?? res.data['url'] ?? res.data['receipt_reference'] ?? res.data['receipt_url'] ?? res.data['storage_path'])?.toString();
      }
      return null;
    } finally {
      if (await tmpFile.exists()) {
        await tmpFile.delete().catchError((_) => tmpFile);
      }
    }
  }

  Future<bool> _syncPODs() async {
    final pendingPODs = await getPendingPods();
    if (pendingPODs.isEmpty) return false;
    var hadFailure = false;

    for (final pod in pendingPODs) {
      try {
        String signatureUrl = '';
        if (pod.signatureBase64.isNotEmpty) {
          signatureUrl = (await _uploadBase64File(
                pod.signatureBase64,
                'pod_sig_${pod.tripId}.png',
                '/api/v1/driver-app/upload-document',
                {'document_type': 'signature', 'trip_id': pod.tripId},
              )) ??
              '';
        }
        final List<String> photos = [];
        if (pod.base64Image.isNotEmpty) {
          final photoUrl = await _uploadBase64File(
            pod.base64Image,
            'pod_photo_${pod.tripId}.jpg',
            '/api/v1/driver-app/upload-document',
            {'document_type': 'pod_photo', 'trip_id': pod.tripId},
          );
          if (photoUrl != null && photoUrl.isNotEmpty) photos.add(photoUrl);
        }

        await dio.post('/api/v1/driver-app/pod/${pod.tripId}', data: {
          'signature_url': signatureUrl,
          'photos': photos,
          'remarks': pod.notes,
          'receiver_name': pod.receiverName.isNotEmpty ? pod.receiverName : 'Verified Receiver',
        });
        if (pod.id != null) await markPodSynced(pod.id!);
      } catch (e) {
        hadFailure = true;
        AppLogger.warning('Failed to sync POD ${pod.id}: $e');
      }
    }
    return hadFailure;
  }

  Future<bool> _syncExpenses() async {
    final pendingExpenses = await getPendingExpenses();
    if (pendingExpenses.isEmpty) return false;
    var hadFailure = false;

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
        }

        final existingRef = (payload['receipt_reference'] ?? payload['receipt_url'])?.toString() ?? '';
        if ((existingRef.isEmpty || existingRef.startsWith('data:image/')) && expense.base64ReceiptImage.isNotEmpty) {
          try {
            final uploadedRef = await _uploadBase64File(
              expense.base64ReceiptImage,
              'offline_receipt_${expense.id}.jpg',
              '/api/v1/expenses/receipt/upload',
              {},
            );
            if (uploadedRef != null && uploadedRef.isNotEmpty) {
              payload['receipt_reference'] = uploadedRef;
              payload['receipt_url'] = uploadedRef;
            }
          } catch (_) {}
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
        if (dioErr.response?.statusCode == 409) {
          await markExpenseSynced(expense.id!);
        } else {
          hadFailure = true;
          AppLogger.warning('Failed to sync expense #${expense.id}: ${dioErr.message}');
        }
      } catch (e) {
        hadFailure = true;
        AppLogger.warning('Unexpected error syncing expense #${expense.id}: $e');
      }
    }
    return hadFailure;
  }
}
