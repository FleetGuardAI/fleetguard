import 'dart:async';
import 'dart:convert';
import 'package:flutter/widgets.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:web_socket_channel/web_socket_channel.dart';
import '../config/app_config.dart';
import '../network/api_client.dart';
import '../router/app_router.dart';
import '../storage/secure_storage.dart';
import './auth_service.dart';
import '../../features/dashboard/presentation/providers/dashboard_provider.dart';
import '../../features/expense/presentation/providers/expense_provider.dart';
import '../../features/maintenance/presentation/providers/maintenance_provider.dart';
import '../../features/documents/presentation/providers/documents_provider.dart';
import '../../features/notifications/presentation/screens/notifications_screen.dart';
import '../../features/trip/presentation/providers/trip_provider.dart';

final ownerConnectionLostProvider = StateProvider<bool>((ref) => false);
final ownerAppForegroundProvider = StateProvider<bool>((ref) => true);

final ownerRealtimeServiceProvider = Provider<OwnerRealtimeService>((ref) {
  final service = OwnerRealtimeService(ref);
  ref.listen<bool>(authStateProvider, (prev, isLoggedIn) {
    if (!isLoggedIn) {
      service.stop();
    } else {
      service.resetAndReconnect();
    }
  });
  ref.onDispose(() => service.dispose());
  return service;
});

class OwnerRealtimeService with WidgetsBindingObserver {
  final Ref _ref;
  WebSocketChannel? _channel;
  StreamSubscription? _sub;
  Timer? _pingTimer;
  Timer? _reconnectTimer;
  bool _disposed = false;
  bool _started = false;
  bool _observerAttached = false;
  int _reconnectAttempts = 0;

  final StreamController<Map<String, dynamic>> _eventsController =
      StreamController<Map<String, dynamic>>.broadcast();

  Stream<Map<String, dynamic>> get events => _eventsController.stream;

  OwnerRealtimeService(this._ref);

  Future<void> start() async {
    if (_disposed) return;
    if (!_observerAttached) {
      WidgetsBinding.instance.addObserver(this);
      _observerAttached = true;
    }
    if (_started) return;
    _started = true;
    await _connect();
  }

  /// Exposed for manual retry banner & post-login reset.
  Future<void> resetAndReconnect() async {
    if (_disposed) return;
    _reconnectAttempts = 0;
    _started = true;
    if (!_observerAttached) {
      WidgetsBinding.instance.addObserver(this);
      _observerAttached = true;
    }
    _reconnectTimer?.cancel();
    await _connect();
    await _ref.read(apiClientProvider).flushPendingActions();
  }

  void stop() {
    _started = false;
    _reconnectAttempts = 0;
    _pingTimer?.cancel();
    _reconnectTimer?.cancel();
    _sub?.cancel();
    _channel?.sink.close();
    _channel = null;
    _ref.read(ownerConnectionLostProvider.notifier).state = false;
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (_disposed) return;
    if (state == AppLifecycleState.resumed) {
      _ref.read(ownerAppForegroundProvider.notifier).state = true;
      if (_ref.read(authStateProvider)) {
        resetAndReconnect();
      }
    } else if (state == AppLifecycleState.paused ||
        state == AppLifecycleState.detached) {
      _ref.read(ownerAppForegroundProvider.notifier).state = false;
      _pingTimer?.cancel();
      _reconnectTimer?.cancel();
      _sub?.cancel();
      _channel?.sink.close();
      _channel = null;
    }
  }

  Future<void> _connect() async {
    if (_disposed || !_started) return;
    if (!_ref.read(ownerAppForegroundProvider)) return;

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

      final uri = Uri.parse(
        '${AppConfig.wsBaseUrl}/api/v1/ws/fleet/$companyId?token=$token',
      );

      await _sub?.cancel();
      await _channel?.sink.close();
      _channel = WebSocketChannel.connect(uri);
      _ref.read(ownerConnectionLostProvider.notifier).state = false;
      _reconnectAttempts = 0;

      _pingTimer?.cancel();
      _pingTimer = Timer.periodic(const Duration(seconds: 30), (_) {
        try {
          _channel?.sink.add(jsonEncode({'type': 'ping'}));
        } catch (_) {}
      });

      _sub = _channel!.stream.listen(
        (raw) {
          try {
            final msg = jsonDecode(raw.toString());
            if (msg is Map) {
              _handleEvent(Map<String, dynamic>.from(msg));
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
    final eventType =
        (msg['event'] ?? msg['type'] ?? '').toString().toLowerCase();
    if (eventType == 'pong' || eventType == 'connection_established') return;

    _eventsController.add(msg);

    if (eventType.contains('location')) {
      return; // High-frequency location updates are consumed directly via stream
    }

    if (eventType.contains('expense') || eventType.contains('payment')) {
      _ref.invalidate(fleetExpensesProvider);
      _ref.invalidate(fleetExpenseAnalyticsProvider);
    }
    if (eventType.contains('trip') || eventType.contains('deviation')) {
      _ref.invalidate(fleetTripsProvider);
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
    if (_disposed || !_started || _reconnectAttempts >= 8) return;
    if (!_ref.read(ownerAppForegroundProvider)) return;
    _reconnectTimer?.cancel();
    _reconnectAttempts++;
    final delay = Duration(seconds: (_reconnectAttempts * 4).clamp(4, 30));
    _reconnectTimer = Timer(delay, _connect);
  }

  void dispose() {
    _disposed = true;
    if (_observerAttached) {
      WidgetsBinding.instance.removeObserver(this);
    }
    _pingTimer?.cancel();
    _reconnectTimer?.cancel();
    _sub?.cancel();
    _channel?.sink.close();
    _eventsController.close();
  }
}
