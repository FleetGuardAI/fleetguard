import 'dart:async';
import 'dart:convert';
import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:web_socket_channel/web_socket_channel.dart';
import '../network/api_client.dart';
import '../storage/secure_storage.dart';
import './auth_service.dart';
import '../../features/dashboard/presentation/providers/dashboard_provider.dart';
import '../../features/expense/presentation/providers/expense_provider.dart';
import '../../features/maintenance/presentation/providers/maintenance_provider.dart';
import '../../features/documents/presentation/providers/documents_provider.dart';
import '../../features/notifications/presentation/screens/notifications_screen.dart';

final ownerConnectionLostProvider = StateProvider<bool>((ref) => false);

final ownerRealtimeServiceProvider = Provider<OwnerRealtimeService>((ref) {
  final service = OwnerRealtimeService(ref);
  ref.onDispose(() => service.dispose());
  return service;
});

class OwnerRealtimeService {
  final Ref _ref;
  WebSocketChannel? _channel;
  Timer? _pingTimer;
  Timer? _reconnectTimer;
  bool _disposed = false;
  bool _started = false;
  int _reconnectAttempts = 0;

  final StreamController<Map<String, dynamic>> _eventsController =
      StreamController<Map<String, dynamic>>.broadcast();

  Stream<Map<String, dynamic>> get events => _eventsController.stream;

  OwnerRealtimeService(this._ref);

  Future<void> start() async {
    if (_started || _disposed) return;
    _started = true;
    await _registerPushToken();
    await _connect();
  }

  Future<void> _registerPushToken() async {
    try {
      final api = _ref.read(apiClientProvider).dio;
      final profile = await _ref.read(userProfileProvider.future);
      if (profile == null) return;
      final tokenValue = 'owner_app_device_${profile.id}_${profile.companyId ?? '0'}';
      await api.put('/api/v1/auth/fcm-token', data: {'fcm_token': tokenValue});
    } catch (e) {
      debugPrint('[OwnerRealtime] FCM token registration skipped: $e');
    }
  }

  Future<void> _connect() async {
    if (_disposed) return;
    try {
      final token = await SecureStorage.getAccessToken();
      if (token == null || token.isEmpty) return;

      String? companyId = (await SecureStorage.getCompanyId())?.toString();
      if (companyId == null || companyId.isEmpty) {
        final profile = await _ref.read(userProfileProvider.future);
        companyId = profile?.companyId;
        if (companyId != null && int.tryParse(companyId) != null) {
          await SecureStorage.setCompanyId(int.parse(companyId));
        }
      }
      if (companyId == null || companyId.isEmpty) return;

      final baseUrl = _ref.read(apiClientProvider).dio.options.baseUrl;
      final wsScheme = baseUrl.startsWith('https') ? 'wss' : 'ws';
      final hostPart = baseUrl.replaceFirst(RegExp(r'^https?://'), '').replaceAll(RegExp(r'/+$'), '');
      final uri = Uri.parse('$wsScheme://$hostPart/api/v1/ws/fleet/$companyId?token=$token');

      _channel?.sink.close();
      _channel = WebSocketChannel.connect(uri);
      _ref.read(ownerConnectionLostProvider.notifier).state = false;
      _reconnectAttempts = 0;

      _pingTimer?.cancel();
      _pingTimer = Timer.periodic(const Duration(seconds: 30), (_) {
        try {
          _channel?.sink.add(jsonEncode({'type': 'ping'}));
        } catch (_) {}
      });

      _channel!.stream.listen(
        (raw) {
          try {
            final msg = jsonDecode(raw.toString());
            if (msg is Map) {
              final map = Map<String, dynamic>.from(msg);
              _handleEvent(map);
            }
          } catch (_) {}
        },
        onError: (_) {
          _ref.read(ownerConnectionLostProvider.notifier).state = true;
          _scheduleReconnect();
        },
        onDone: () {
          _scheduleReconnect();
        },
      );
    } catch (e) {
      debugPrint('[OwnerRealtime] WebSocket connect error: $e');
      _ref.read(ownerConnectionLostProvider.notifier).state = true;
      _scheduleReconnect();
    }
  }

  void _handleEvent(Map<String, dynamic> msg) {
    final eventType = (msg['event'] ?? msg['type'] ?? '').toString().toLowerCase();
    if (eventType == 'pong') return;

    _eventsController.add(msg);

    if (eventType.contains('expense')) {
      _ref.invalidate(fleetExpensesProvider);
      _ref.invalidate(fleetExpenseAnalyticsProvider);
    }
    if (eventType.contains('maintenance') || eventType.contains('breakdown')) {
      _ref.invalidate(maintenanceRecordsProvider);
      _ref.invalidate(maintenanceAnalyticsProvider);
      _ref.invalidate(breakdownTicketsProvider);
    }
    if (eventType.contains('document') || eventType.contains('expir')) {
      _ref.invalidate(ownerDocumentsListProvider);
      _ref.invalidate(ownerDocumentExpirySummaryProvider);
    }
    _ref.invalidate(notificationsProvider);
    _ref.invalidate(unreadNotificationsCountProvider);
    _ref.invalidate(dashboardKPIsProvider);
    _ref.invalidate(recentActivityProvider);
  }

  void _scheduleReconnect() {
    if (_disposed || _reconnectAttempts >= 8) return;
    _reconnectTimer?.cancel();
    _reconnectAttempts++;
    final delay = Duration(seconds: (_reconnectAttempts * 4).clamp(4, 30));
    _reconnectTimer = Timer(delay, _connect);
  }

  void dispose() {
    _disposed = true;
    _pingTimer?.cancel();
    _reconnectTimer?.cancel();
    _channel?.sink.close();
    _eventsController.close();
  }
}
