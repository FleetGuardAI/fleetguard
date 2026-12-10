import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import '../../features/auth/presentation/screens/login_screen.dart';
import '../../features/auth/presentation/screens/splash_screen.dart';
import '../../features/copilot/presentation/screens/copilot_screen.dart';
import '../../features/dashboard/presentation/screens/dashboard_screen.dart';
import '../../features/documents/presentation/screens/documents_screen.dart';
import '../../features/expense/presentation/screens/add_expense_screen.dart';
import '../../features/expense/presentation/screens/finance_screen.dart';
import '../../features/fleet/presentation/screens/add_driver_screen.dart';
import '../../features/fleet/presentation/screens/add_hardware_asset_screen.dart';
import '../../features/fleet/presentation/screens/add_truck_screen.dart';
import '../../features/fleet/presentation/screens/fleet_screen.dart';
import '../../features/fleet/presentation/screens/invite_driver_screen.dart';
import '../../features/fuel/presentation/screens/fuel_screen.dart';
import '../../features/intelligence/presentation/screens/intelligence_screen.dart';
import '../../features/maintenance/presentation/screens/maintenance_screen.dart';
import '../../features/more/presentation/screens/profile_screen.dart';
import '../../features/more/presentation/screens/settings_screen.dart';
import '../../features/navigation/presentation/screens/scaffold_with_nav_bar.dart';
import '../../features/notifications/presentation/screens/notifications_screen.dart';
import '../../features/operations/presentation/screens/operations_screen.dart';
import '../../features/payments/presentation/screens/payments_screen.dart';
import '../../features/profile/presentation/screens/team_management_screen.dart';
import '../../features/support/presentation/screens/support_screen.dart';
import '../../features/tracking/presentation/screens/live_tracking_screen.dart';
import '../../features/trip/presentation/screens/create_trip_screen.dart';
import '../../features/trip/presentation/screens/trips_screen.dart';
import '../storage/secure_storage.dart';

final authStateProvider = StateProvider<bool>((ref) => false);

class RouterNotifier extends ChangeNotifier {
  final Ref _ref;
  bool _initialized = false;
  bool _hasError = false;

  bool get initialized => _initialized;
  bool get hasError => _hasError;

  RouterNotifier(this._ref) {
    _ref.listen<bool>(authStateProvider, (_, __) {
      notifyListeners();
    });
    _init();
  }

  Future<void> retryInit() async {
    _hasError = false;
    notifyListeners();
    await _init();
  }

  Future<void> forceLogin() async {
    await SecureStorage.clearAuth();
    _ref.read(authStateProvider.notifier).state = false;
    _hasError = false;
    _initialized = true;
    notifyListeners();
  }

  Future<void> _init() async {
    try {
      final token = await SecureStorage.getAccessToken();
      _ref.read(authStateProvider.notifier).state =
          token != null && token.isNotEmpty;
      _hasError = false;
      _initialized = true;
    } catch (_) {
      _hasError = true;
    } finally {
      notifyListeners();
    }
  }
}

final routerNotifierProvider = Provider<RouterNotifier>((ref) {
  return RouterNotifier(ref);
});

final appRouterProvider = Provider<GoRouter>((ref) {
  final notifier = ref.watch(routerNotifierProvider);

  return GoRouter(
    initialLocation: '/dashboard',
    refreshListenable: notifier,
    redirect: (context, state) {
      if (!notifier.initialized) {
        return '/splash';
      }

      if (state.matchedLocation == '/home') {
        return '/dashboard';
      }

      final isLoggedIn = ref.read(authStateProvider);
      final isAuthRoute = state.matchedLocation == '/auth/qr-scan' ||
          state.matchedLocation == '/login';
      final isSplashRoute = state.matchedLocation == '/splash';

      if (!isLoggedIn && !isAuthRoute) {
        return '/auth/qr-scan';
      }
      if (isLoggedIn && (isAuthRoute || isSplashRoute)) {
        return '/dashboard';
      }
      return null;
    },
    routes: [
      GoRoute(
        path: '/splash',
        builder: (context, state) => const SplashScreen(),
      ),
      GoRoute(
        path: '/auth/qr-scan',
        builder: (context, state) => const LoginScreen(),
      ),
      GoRoute(
        path: '/login',
        builder: (context, state) => const LoginScreen(),
      ),
      GoRoute(
        path: '/home',
        redirect: (_, __) => '/dashboard',
      ),
      ShellRoute(
        builder: (context, state, child) {
          return ScaffoldWithNavBar(child: child);
        },
        routes: [
          GoRoute(
            path: '/dashboard',
            builder: (context, state) => const DashboardScreen(),
          ),
          GoRoute(
            path: '/fleet',
            builder: (context, state) {
              final tab = state.uri.queryParameters['tab'];
              int initialTab = 0;
              if (tab == 'drivers') initialTab = 1;
              if (tab == 'hardware') initialTab = 2;
              if (tab == 'vehicle-docs') initialTab = 3;
              if (tab == 'driver-docs') initialTab = 4;
              return FleetScreen(initialTab: initialTab);
            },
          ),
          GoRoute(
            path: '/fleet/add-driver',
            builder: (context, state) => const AddDriverScreen(),
          ),
          GoRoute(
            path: '/fleet/invite-driver',
            builder: (context, state) => const InviteDriverScreen(),
          ),
          GoRoute(
            path: '/fleet/add-truck',
            builder: (context, state) => const AddTruckScreen(),
          ),
          GoRoute(
            path: '/fleet/add-device',
            builder: (context, state) => const AddHardwareAssetScreen(),
          ),
          GoRoute(
            path: '/operations',
            builder: (context, state) => const OperationsScreen(),
          ),
          GoRoute(
            path: '/intelligence',
            builder: (context, state) => const IntelligenceScreen(),
          ),
          GoRoute(
            path: '/profile',
            builder: (context, state) => const ProfileScreen(),
          ),
          GoRoute(
            path: '/trips',
            builder: (context, state) => const TripsScreen(),
          ),
          GoRoute(
            path: '/finance',
            builder: (context, state) => const FinanceScreen(),
          ),
          GoRoute(
            path: '/copilot',
            builder: (context, state) {
              final contextType = state.uri.queryParameters['contextType'];
              final contextId = state.uri.queryParameters['contextId'];
              final contextLabel = state.uri.queryParameters['contextLabel'];
              return CopilotScreen(
                contextType: contextType,
                contextId: contextId,
                contextLabel: contextLabel,
              );
            },
          ),
        ],
      ),
      GoRoute(
        path: '/trips/create',
        builder: (context, state) => const CreateTripScreen(),
      ),
      GoRoute(
        path: '/finance/add-expense',
        builder: (context, state) => const AddExpenseScreen(),
      ),
      GoRoute(
        path: '/fuel',
        builder: (context, state) => const FuelScreen(),
      ),
      GoRoute(
        path: '/payments',
        builder: (context, state) => const PaymentsScreen(),
      ),
      GoRoute(
        path: '/team',
        builder: (context, state) => const TeamManagementScreen(),
      ),
      GoRoute(
        path: '/tracking',
        builder: (context, state) => const LiveTrackingScreen(),
      ),
      GoRoute(
        path: '/settings',
        builder: (context, state) => const SettingsScreen(),
      ),
      GoRoute(
        path: '/notifications',
        builder: (context, state) => const NotificationsScreen(),
      ),
      GoRoute(
        path: '/maintenance',
        builder: (context, state) => const MaintenanceScreen(),
      ),
      GoRoute(
        path: '/documents',
        builder: (context, state) => const OwnerDocumentsScreen(),
      ),
      GoRoute(
        path: '/support',
        builder: (context, state) => const SupportScreen(),
      ),
    ],
  );
});
