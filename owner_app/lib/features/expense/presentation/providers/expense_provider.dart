import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../../core/services/owner_realtime_service.dart';
import '../../data/expense_repository.dart';

final expenseStatusFilterProvider = StateProvider<String>((ref) => 'ALL');
final expenseCategoryFilterProvider = StateProvider<String>((ref) => 'ALL');

final fleetExpensesProvider = StreamProvider.autoDispose<List<Map<String, dynamic>>>((ref) async* {
  final repo = ref.watch(fleetExpenseRepositoryProvider);
  final status = ref.watch(expenseStatusFilterProvider);
  final category = ref.watch(expenseCategoryFilterProvider);

  yield await repo.listFleetExpenses(status: status, category: category);

  while (true) {
    await Future.delayed(const Duration(seconds: 20));
    if (!ref.read(ownerAppForegroundProvider)) continue;
    try {
      yield await repo.listFleetExpenses(status: status, category: category);
    } catch (_) {
      continue;
    }
  }
});

final fleetWalletTransactionsProvider = FutureProvider.autoDispose<List<Map<String, dynamic>>>((ref) async {
  final repo = ref.watch(fleetExpenseRepositoryProvider);
  return repo.listWalletTransactions();
});

final fleetExpenseAnalyticsProvider = StreamProvider.autoDispose<Map<String, dynamic>>((ref) async* {
  final repo = ref.watch(fleetExpenseRepositoryProvider);

  yield await repo.getExpenseAnalytics();

  while (true) {
    await Future.delayed(const Duration(seconds: 25));
    if (!ref.read(ownerAppForegroundProvider)) continue;
    try {
      yield await repo.getExpenseAnalytics();
    } catch (_) {
      continue;
    }
  }
});
