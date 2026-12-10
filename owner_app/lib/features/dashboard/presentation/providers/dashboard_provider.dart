import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../../core/services/owner_realtime_service.dart';
import '../../data/dashboard_repository.dart';

final dashboardSyncWarningProvider = StateProvider<String?>((ref) => null);

final dashboardKPIsProvider = StreamProvider<DashboardKPIs>((ref) async* {
  final repository = ref.watch(dashboardRepositoryProvider);

  final initial = await repository.getKPIs();
  ref.read(dashboardSyncWarningProvider.notifier).state =
      initial.isFromCache ? 'Showing cached data (offline)' : null;
  yield initial;

  while (true) {
    await Future.delayed(const Duration(seconds: 20));
    if (!ref.read(ownerAppForegroundProvider)) continue;
    try {
      final next = await repository.getKPIs();
      ref.read(dashboardSyncWarningProvider.notifier).state =
          next.isFromCache ? 'Showing cached data (offline)' : null;
      yield next;
    } catch (e) {
      ref.read(dashboardSyncWarningProvider.notifier).state =
          'Sync delayed: ${e.toString()}';
    }
  }
});

final recentActivityProvider =
    StreamProvider<List<RecentActivityItem>>((ref) async* {
  final repository = ref.watch(dashboardRepositoryProvider);
  yield await repository.getRecentActivity();

  while (true) {
    await Future.delayed(const Duration(seconds: 25));
    if (!ref.read(ownerAppForegroundProvider)) continue;
    try {
      yield await repository.getRecentActivity();
    } catch (_) {
      continue;
    }
  }
});
