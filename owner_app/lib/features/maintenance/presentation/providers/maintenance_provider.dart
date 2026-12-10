import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../data/maintenance_repository.dart';

final maintenanceAnalyticsProvider = FutureProvider.autoDispose<Map<String, dynamic>>((ref) async {
  return ref.watch(ownerMaintenanceRepositoryProvider).getAnalytics();
});

final maintenanceRecordsProvider = FutureProvider.autoDispose<List<Map<String, dynamic>>>((ref) async {
  return ref.watch(ownerMaintenanceRepositoryProvider).listMaintenanceRecords();
});

final maintenanceSchedulesProvider = FutureProvider.autoDispose<List<Map<String, dynamic>>>((ref) async {
  return ref.watch(ownerMaintenanceRepositoryProvider).listSchedules();
});

final breakdownTicketsProvider = FutureProvider.autoDispose<List<Map<String, dynamic>>>((ref) async {
  return ref.watch(ownerMaintenanceRepositoryProvider).listBreakdowns();
});

final sparePartsInventoryProvider = FutureProvider.autoDispose<List<Map<String, dynamic>>>((ref) async {
  return ref.watch(ownerMaintenanceRepositoryProvider).listInventory();
});
