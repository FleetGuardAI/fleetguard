import 'dart:async';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../core/network/api_client.dart';
import '../../../core/services/owner_realtime_service.dart';
import '../data/today_repository.dart';
import '../models/today_feed_models.dart';

final todayFeedProvider =
    StateNotifierProvider.autoDispose<TodayFeedNotifier, AsyncValue<TodayFeedData>>(
  (ref) {
    final repo = ref.watch(todayRepositoryProvider);
    final realtime = ref.watch(ownerRealtimeServiceProvider);
    return TodayFeedNotifier(repo, realtime);
  },
);

class TodayFeedNotifier extends StateNotifier<AsyncValue<TodayFeedData>> {
  final TodayRepository _repo;
  final OwnerRealtimeService _realtime;
  StreamSubscription<Map<String, dynamic>>? _wsSub;

  TodayFeedNotifier(this._repo, this._realtime)
      : super(const AsyncValue.loading()) {
    load();
    _wsSub = _realtime.events.listen((msg) {
      final type = (msg['event'] ?? msg['type'] ?? '').toString().toLowerCase();
      if (type == 'approval_queue.created' ||
          type == 'approval_queue.resolved' ||
          type == 'expense_submitted' ||
          type == 'trip_updated') {
        refreshSilent();
      }
    });
  }

  @override
  void dispose() {
    _wsSub?.cancel();
    super.dispose();
  }

  Future<void> load() async {
    state = const AsyncValue.loading();
    try {
      final data = await _repo.getTodayFeed();
      if (mounted) {
        state = AsyncValue.data(data);
      }
    } catch (e, st) {
      if (mounted) {
        state = AsyncValue.error(e, st);
      }
    }
  }

  Future<void> refresh() async {
    try {
      final data = await _repo.getTodayFeed();
      if (mounted) {
        state = AsyncValue.data(data);
      }
    } catch (e, st) {
      if (mounted && !state.hasValue) {
        state = AsyncValue.error(e, st);
      }
    }
  }

  Future<void> refreshSilent() async {
    try {
      final data = await _repo.getTodayFeed();
      if (mounted) {
        state = AsyncValue.data(data);
      }
    } catch (_) {}
  }

  /// Optimistically removes [card] and decrements `pendingCount`.
  /// If the POST call fails, rolls back to the previous state and returns an error message.
  Future<String?> resolveCard({
    required TodayActionCard card,
    required String decision,
  }) async {
    final previous = state.valueOrNull;
    if (previous == null) return 'Feed not loaded yet.';

    final updatedCards =
        previous.actionCards.where((c) => c.id != card.id).toList();
    final nextPending = (previous.summary.pendingCount - 1).clamp(0, 999999);
    final nextLeaks = (decision == 'HOLD' && card.cardType == 'FUEL_LEAK')
        ? previous.summary.leaksCaughtMtdInr + card.rupeeImpact
        : previous.summary.leaksCaughtMtdInr;

    state = AsyncValue.data(
      previous.copyWith(
        summary: previous.summary.copyWith(
          pendingCount: nextPending,
          leaksCaughtMtdInr: nextLeaks,
        ),
        actionCards: updatedCards,
      ),
    );

    try {
      await _repo.resolveApproval(approvalId: card.id, decision: decision);
      return null;
    } catch (e) {
      // Roll back optimistic update on failure
      if (mounted) {
        state = AsyncValue.data(previous);
      }
      return ApiException.fromDio(e).message;
    }
  }
}
