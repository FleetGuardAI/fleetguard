import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'core/config/theme/app_theme.dart';
import 'core/routing/app_router.dart';
import 'l10n/driver_strings.dart';

import 'core/services/auth_service.dart';
import 'features/dashboard/presentation/providers/dashboard_providers.dart';
import 'features/wallet/presentation/providers/wallet_provider.dart';
import 'features/expense/presentation/providers/expense_provider.dart';
import 'features/documents/presentation/providers/documents_provider.dart';
import 'features/notifications/data/notification_repository.dart';

final appResumeProfileSyncProvider = Provider<Future<bool> Function()>((ref) {
  return ref.read(authServiceProvider).syncProfile;
});

class FleetGuardDriverApp extends ConsumerStatefulWidget {
  const FleetGuardDriverApp({super.key});

  @override
  ConsumerState<FleetGuardDriverApp> createState() => _FleetGuardDriverAppState();
}

class _FleetGuardDriverAppState extends ConsumerState<FleetGuardDriverApp> with WidgetsBindingObserver {
  Future<void>? _resumeSynchronization;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state != AppLifecycleState.resumed || _resumeSynchronization != null) return;
    _resumeSynchronization = _synchronizeAfterResume();
  }

  Future<void> _synchronizeAfterResume() async {
    try {
      final profileSynced = await ref.read(appResumeProfileSyncProvider)();
      if (!mounted || !profileSynced) return;

      ref.invalidate(driverProfileProvider);
      ref.invalidate(assignedVehicleProvider);
      ref.invalidate(todayTripsProvider);
      ref.invalidate(walletSummaryProvider);
      ref.invalidate(driverExpensesProvider);
      ref.invalidate(documentsProvider);
      ref.invalidate(notificationsProvider);
    } finally {
      _resumeSynchronization = null;
    }
  }

  @override
  Widget build(BuildContext context) {
    final router = ref.watch(appRouterProvider);
    final driverLocale = ref.watch(driverLocaleProvider);

    return MaterialApp.router(
      title: 'SC1 Driver',
      debugShowCheckedModeBanner: false,
      theme: AppTheme.lightTheme,
      themeMode: ThemeMode.light,
      locale: driverLocale == DriverLocale.hi
          ? const Locale('hi')
          : const Locale('en'),
      supportedLocales: const [Locale('en'), Locale('hi')],
      localizationsDelegates: const [
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      routerConfig: router,
    );
  }
}
