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

  Future<String?> renewCompliance({
    required TodayActionCard card,
    required int vehicleId,
    required String docType,
    required String newExpiryDate,
    String? stagedUploadId,
  }) async {
    final previous = state.valueOrNull;
    try {
      await _repo.renewVehicleCompliance(
        vehicleId: vehicleId,
        docType: docType,
        newExpiryDate: newExpiryDate,
        stagedUploadId: stagedUploadId,
      );
      if (mounted && previous != null) {
        final updatedCards =
            previous.actionCards.where((c) => c.id != card.id).toList();
        final nextPending = (previous.summary.pendingCount - 1).clamp(0, 999999);
        state = AsyncValue.data(
          previous.copyWith(
            summary: previous.summary.copyWith(pendingCount: nextPending),
            actionCards: updatedCards,
          ),
        );
      }
      return null;
    } catch (e) {
      return ApiException.fromDio(e).message;
    }
  }

  Future<String?> snoozeCompliance({
    required TodayActionCard card,
    int days = 3,
  }) async {
    final previous = state.valueOrNull;
    if (previous == null) return 'Feed not loaded yet.';

    final updatedCards =
        previous.actionCards.where((c) => c.id != card.id).toList();
    final nextPending = (previous.summary.pendingCount - 1).clamp(0, 999999);
    state = AsyncValue.data(
      previous.copyWith(
        summary: previous.summary.copyWith(pendingCount: nextPending),
        actionCards: updatedCards,
      ),
    );

    try {
      await _repo.snoozeComplianceAlert(alertId: card.id, days: days);
      return null;
    } catch (e) {
      if (mounted) {
        state = AsyncValue.data(previous);
      }
      return ApiException.fromDio(e).message;
    }
  }
}

class MorningBriefingItem {
  final String title;
  final String summary;

  const MorningBriefingItem({
    required this.title,
    required this.summary,
  });

  factory MorningBriefingItem.fromMap(Map<dynamic, dynamic> map) {
    return MorningBriefingItem(
      title: (map['title'] ?? 'Alert').toString(),
      summary: (map['summary'] ?? '').toString(),
    );
  }
}

class MorningBriefingState {
  final String? headline;
  final String? todayScript;
  final List<MorningBriefingItem> items;
  final bool hasLoaded;
  final bool isBriefingLoading;
  final bool isAudioLoading;

  const MorningBriefingState({
    this.headline,
    this.todayScript,
    this.items = const [],
    this.hasLoaded = false,
    this.isBriefingLoading = false,
    this.isAudioLoading = false,
  });

  MorningBriefingState copyWith({
    String? headline,
    String? todayScript,
    List<MorningBriefingItem>? items,
    bool? hasLoaded,
    bool? isBriefingLoading,
    bool? isAudioLoading,
  }) {
    return MorningBriefingState(
      headline: headline ?? this.headline,
      todayScript: todayScript ?? this.todayScript,
      items: items ?? this.items,
      hasLoaded: hasLoaded ?? this.hasLoaded,
      isBriefingLoading: isBriefingLoading ?? this.isBriefingLoading,
      isAudioLoading: isAudioLoading ?? this.isAudioLoading,
    );
  }
}

final morningBriefingProvider =
    StateNotifierProvider.autoDispose<MorningBriefingNotifier, MorningBriefingState>(
  (ref) {
    final repo = ref.watch(todayRepositoryProvider);
    return MorningBriefingNotifier(repo);
  },
);

class MorningBriefingNotifier extends StateNotifier<MorningBriefingState> {
  final TodayRepository _repo;
  Future<void>? _inFlightBriefing;

  MorningBriefingNotifier(this._repo) : super(const MorningBriefingState());

  Future<void> loadBriefing({bool refresh = false}) {
    if (_inFlightBriefing != null) {
      return _inFlightBriefing!;
    }
    if (state.hasLoaded && !refresh) {
      return Future<void>.value();
    }
    final future = _fetchBriefing();
    _inFlightBriefing = future;
    return future;
  }

  Future<void> _fetchBriefing() async {
    state = state.copyWith(isBriefingLoading: true);
    try {
      final data = await _repo.getMorningBriefingDetails();
      if (!mounted) return;
      if (data != null) {
        final rawItems = data['items'] is List
            ? (data['items'] as List).whereType<Map>().toList()
            : const <Map>[];
        final parsedItems =
            rawItems.map((e) => MorningBriefingItem.fromMap(e)).toList();
        final script = data['today_script']?.toString().trim();
        final headline = data['headline']?.toString();
        state = state.copyWith(
          headline: headline ?? state.headline,
          todayScript: (script != null && script.isNotEmpty)
              ? script
              : state.todayScript,
          items: parsedItems,
          hasLoaded: true,
          isBriefingLoading: false,
        );
      } else {
        state = state.copyWith(isBriefingLoading: false);
      }
    } finally {
      _inFlightBriefing = null;
      if (mounted && state.isBriefingLoading) {
        state = state.copyWith(isBriefingLoading: false);
      }
    }
  }

  void setAudioLoading(bool loading) {
    if (state.isAudioLoading == loading) return;
    state = state.copyWith(isAudioLoading: loading);
  }
}
