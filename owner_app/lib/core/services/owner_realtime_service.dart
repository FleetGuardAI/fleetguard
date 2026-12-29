import 'dart:async';
import 'dart:convert';
import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart' show visibleForTesting;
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
  final Future<String?> Function()? _refreshTokenFn;
  final WebSocketChannel Function(Uri uri)? _channelBuilder;
  WebSocketChannel? _channel;
  StreamSubscription? _sub;
  Timer? _pingTimer;
  Timer? _pongTimeoutTimer;
  Timer? _reconnectTimer;
  bool _disposed = false;
  bool _started = false;
  bool _observerAttached = false;
  bool _needsTokenRefresh = false;
  bool _awaitingPong = false;
  int _reconnectAttempts = 0;

  @visibleForTesting
  int get reconnectAttempts => _reconnectAttempts;

  final StreamController<Map<String, dynamic>> _eventsController =
      StreamController<Map<String, dynamic>>.broadcast();

  Stream<Map<String, dynamic>> get events => _eventsController.stream;

  OwnerRealtimeService(
    this._ref, {
    Future<String?> Function()? refreshTokenFn,
    WebSocketChannel Function(Uri uri)? channelBuilder,
  })  : _refreshTokenFn = refreshTokenFn,
        _channelBuilder = channelBuilder;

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
    _needsTokenRefresh = false;
    _awaitingPong = false;
    _pingTimer?.cancel();
    _pongTimeoutTimer?.cancel();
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
      _pongTimeoutTimer?.cancel();
      _reconnectTimer?.cancel();
      _sub?.cancel();
      _channel?.sink.close();
      _channel = null;
    }
  }

  Future<String?> _refreshAccessToken() async {
    if (_refreshTokenFn != null) {
      return await _refreshTokenFn!();
    }
    try {
      final refreshToken = await SecureStorage.getRefreshToken();
      if (refreshToken == null || refreshToken.isEmpty) {
        return null;
      }
      final refreshDio = Dio(
        BaseOptions(
          baseUrl: AppConfig.normalizedApiBaseUrl,
          connectTimeout: const Duration(seconds: 20),
          receiveTimeout: const Duration(seconds: 20),
        ),
      );
      final response = await refreshDio.post(
        '/api/v1/auth/refresh',
        data: {'refresh_token': refreshToken},
      );
      final data = response.data;
      if (data is Map && data['access_token'] != null) {
        final newAccess = data['access_token'].toString();
        await SecureStorage.setAccessToken(newAccess);
        final newRefresh = data['refresh_token']?.toString();
        if (newRefresh != null && newRefresh.isNotEmpty) {
          await SecureStorage.setRefreshToken(newRefresh);
        }
        return newAccess;
      }
      return null;
    } catch (e) {
      debugPrint('[OwnerRealtime] Token refresh failed: $e');
      return null;
    }
  }

  Future<void> _connect() async {
    if (_disposed || !_started) return;
    if (!_ref.read(ownerAppForegroundProvider)) return;

    try {
      var token = await SecureStorage.getAccessToken();
      if (_needsTokenRefresh || token == null || token.isEmpty) {
        final refreshed = await _refreshAccessToken();
        if (refreshed != null && refreshed.isNotEmpty) {
          token = refreshed;
          _needsTokenRefresh = false;
        } else if (token == null || token.isEmpty || _needsTokenRefresh) {
          _ref.read(ownerConnectionLostProvider.notifier).state = true;
          stop();
          await SecureStorage.clearAuth();
          _ref.read(authStateProvider.notifier).state = false;
          return;
        }
      }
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

      _pingTimer?.cancel();
      _pongTimeoutTimer?.cancel();
      _awaitingPong = false;
      await _sub?.cancel();
      await _channel?.sink.close();
      _channel = _channelBuilder != null
          ? _channelBuilder!(uri)
          : WebSocketChannel.connect(uri);

      _pingTimer = Timer.periodic(const Duration(seconds: 30), (_) {
        if (_disposed || !_started) return;
        try {
          _awaitingPong = true;
          _channel?.sink.add(jsonEncode({'type': 'ping'}));
          _pongTimeoutTimer?.cancel();
          _pongTimeoutTimer = Timer(const Duration(seconds: 15), () {
            if (_disposed || !_started || !_awaitingPong) return;
            debugPrint('[OwnerRealtime] Ping/pong timeout — closing stale socket');
            _awaitingPong = false;
            _pingTimer?.cancel();
            _sub?.cancel();
            _channel?.sink.close();
            _channel = null;
            _ref.read(ownerConnectionLostProvider.notifier).state = true;
            _scheduleReconnect();
          });
        } catch (_) {
          _ref.read(ownerConnectionLostProvider.notifier).state = true;
          _scheduleReconnect();
        }
      });

      _sub = _channel!.stream.listen(
        (raw) {
          // Handshake/frame received cleanly: now reset reconnect counter & connection-lost flag
          _awaitingPong = false;
          _pongTimeoutTimer?.cancel();
          _reconnectAttempts = 0;
          _needsTokenRefresh = false;
          if (_ref.read(ownerConnectionLostProvider)) {
            _ref.read(ownerConnectionLostProvider.notifier).state = false;
          }
          try {
            final msg = jsonDecode(raw.toString());
            if (msg is Map) {
              _handleEvent(Map<String, dynamic>.from(msg));
            }
          } catch (_) {}
        },
        onError: (_) {
          _pingTimer?.cancel();
          _pongTimeoutTimer?.cancel();
          _awaitingPong = false;
          _needsTokenRefresh = true;
          _ref.read(ownerConnectionLostProvider.notifier).state = true;
          _scheduleReconnect();
        },
        onDone: () {
          _pingTimer?.cancel();
          _pongTimeoutTimer?.cancel();
          _awaitingPong = false;
          if (_channel?.closeCode == 1008) {
            _needsTokenRefresh = true;
          }
          _ref.read(ownerConnectionLostProvider.notifier).state = true;
          _scheduleReconnect();
        },
      );
    } catch (e) {
      debugPrint('[OwnerRealtime] WebSocket connect error: $e');
      _pingTimer?.cancel();
      _pongTimeoutTimer?.cancel();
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
    _pongTimeoutTimer?.cancel();
    _reconnectTimer?.cancel();
    _sub?.cancel();
    _channel?.sink.close();
    _eventsController.close();
  }
}
