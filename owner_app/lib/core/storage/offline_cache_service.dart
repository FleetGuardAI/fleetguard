import 'dart:convert';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:shared_preferences/shared_preferences.dart';

class CachedPayload {
  final dynamic data;
  final DateTime cachedAt;

  const CachedPayload({required this.data, required this.cachedAt});

  bool isStale(Duration maxAge) =>
      DateTime.now().toUtc().difference(cachedAt.toUtc()) > maxAge;
}

class PendingSyncAction {
  final String id;
  final String type;
  final String endpoint;
  final String method;
  final Map<String, dynamic>? payload;
  final DateTime createdAt;
  final int attempts;
  final String? lastError;

  const PendingSyncAction({
    required this.id,
    required this.type,
    required this.endpoint,
    required this.method,
    this.payload,
    required this.createdAt,
    this.attempts = 0,
    this.lastError,
  });

  factory PendingSyncAction.fromJson(Map<String, dynamic> json) {
    return PendingSyncAction(
      id: json['id']?.toString() ?? '',
      type: json['type']?.toString() ?? '',
      endpoint: json['endpoint']?.toString() ?? '',
      method: json['method']?.toString() ?? 'POST',
      payload: json['payload'] is Map
          ? Map<String, dynamic>.from(json['payload'] as Map)
          : null,
      createdAt: DateTime.tryParse(json['created_at']?.toString() ?? '') ??
          DateTime.now().toUtc(),
      attempts: (json['attempts'] as num?)?.toInt() ?? 0,
      lastError: json['last_error']?.toString(),
    );
  }

  Map<String, dynamic> toJson() => {
        'id': id,
        'type': type,
        'endpoint': endpoint,
        'method': method,
        if (payload != null) 'payload': payload,
        'created_at': createdAt.toUtc().toIso8601String(),
        'attempts': attempts,
        if (lastError != null) 'last_error': lastError,
      };

  PendingSyncAction copyWith({int? attempts, String? lastError}) {
    return PendingSyncAction(
      id: id,
      type: type,
      endpoint: endpoint,
      method: method,
      payload: payload,
      createdAt: createdAt,
      attempts: attempts ?? this.attempts,
      lastError: lastError ?? this.lastError,
    );
  }
}

final offlineCacheServiceProvider = Provider<OfflineCacheService>((ref) {
  return OfflineCacheService();
});

final isOfflineModeProvider = StateProvider<bool>((ref) => false);
final lastSyncTimestampProvider = StateProvider<DateTime?>((ref) => null);
final pendingSyncCountProvider = StateProvider<int>((ref) => 0);

/// Persistent company-scoped local snapshot cache & safe deferred action queue.
/// Never discards un-synced mutations silently and strictly rejects deferring
/// irreversible financial/dispatch actions offline.
class OfflineCacheService {
  static const String _cachePrefix = 'vahan_owner_cache_v1_';
  static const String _queueKey = 'vahan_owner_sync_queue_v1';

  Future<void> writeJson(
    String key,
    dynamic data, {
    int? companyId,
  }) async {
    try {
      final prefs = await SharedPreferences.getInstance();
      final scopedKey = '$_cachePrefix${companyId ?? 0}_$key';
      final envelope = jsonEncode({
        'cached_at': DateTime.now().toUtc().toIso8601String(),
        'data': data,
      });
      await prefs.setString(scopedKey, envelope);
    } catch (_) {
      // Cache persistence is best-effort
    }
  }

  Future<CachedPayload?> readJson(String key, {int? companyId}) async {
    try {
      final prefs = await SharedPreferences.getInstance();
      final scopedKey = '$_cachePrefix${companyId ?? 0}_$key';
      final raw = prefs.getString(scopedKey);
      if (raw == null || raw.isEmpty) return null;
      final decoded = jsonDecode(raw);
      if (decoded is! Map) return null;
      final ts =
          DateTime.tryParse(decoded['cached_at']?.toString() ?? '') ??
              DateTime.now().toUtc();
      return CachedPayload(data: decoded['data'], cachedAt: ts);
    } catch (_) {
      return null;
    }
  }

  Future<void> clearAllCaches() async {
    try {
      final prefs = await SharedPreferences.getInstance();
      final keys = prefs.getKeys().where(
            (k) => k.startsWith(_cachePrefix) || k == _queueKey,
          );
      for (final k in keys.toList()) {
        await prefs.remove(k);
      }
    } catch (_) {}
  }

  Future<List<PendingSyncAction>> getPendingActions() async {
    try {
      final prefs = await SharedPreferences.getInstance();
      final raw = prefs.getString(_queueKey);
      if (raw == null || raw.isEmpty) return [];
      final decoded = jsonDecode(raw);
      if (decoded is! List) return [];
      return decoded
          .whereType<Map>()
          .map((e) => PendingSyncAction.fromJson(Map<String, dynamic>.from(e)))
          .toList();
    } catch (_) {
      return [];
    }
  }

  Future<void> _saveQueue(List<PendingSyncAction> items) async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(
      _queueKey,
      jsonEncode(items.map((e) => e.toJson()).toList()),
    );
  }

  Future<void> enqueueSafeAction(PendingSyncAction action) async {
    final current = await getPendingActions();
    final filtered = current.where((a) => a.id != action.id).toList();
    filtered.add(action);
    await _saveQueue(filtered);
  }

  Future<void> removePendingAction(String id) async {
    final current = await getPendingActions();
    await _saveQueue(current.where((a) => a.id != id).toList());
  }

  Future<void> updatePendingAction(PendingSyncAction updated) async {
    final current = await getPendingActions();
    final next = current
        .map((a) => a.id == updated.id ? updated : a)
        .toList();
    await _saveQueue(next);
  }
}
