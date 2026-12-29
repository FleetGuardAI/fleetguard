import 'dart:async';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:fleetguard_owner/core/storage/offline_cache_service.dart';
import 'package:fleetguard_owner/core/theme/app_theme.dart';
import 'package:fleetguard_owner/features/today/data/today_repository.dart';
import 'package:fleetguard_owner/features/today/models/today_feed_models.dart';
import 'package:fleetguard_owner/features/today/ui/today_screen.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

class _FakeTodayRepository extends TodayRepository {
  TodayFeedData feed;
  bool failResolve;
  bool failAudio;
  Completer<Uint8List>? pendingAudioCompleter;
  String? todayScript;

  _FakeTodayRepository({
    required this.feed,
    this.failResolve = false,
    this.failAudio = false,
    this.pendingAudioCompleter,
    this.todayScript,
  }) : super(Dio(), OfflineCacheService());

  @override
  Future<TodayFeedData> getTodayFeed() async => feed;

  @override
  Future<Uint8List> fetchMorningBriefingAudioBytes({
    String lang = 'hinglish',
  }) async {
    if (pendingAudioCompleter != null) {
      return pendingAudioCompleter!.future;
    }
    if (failAudio) {
      throw Exception('Audio network error');
    }
    return Uint8List.fromList([73, 68, 51, 1, 2, 3]);
  }

  @override
  Future<Map<String, dynamic>?> getMorningBriefingDetails() async {
    return {
      'headline': feed.summary.briefingPreviewText,
      if (todayScript != null) 'today_script': todayScript,
      'items': const [],
    };
  }

  @override
  Future<Map<String, dynamic>> resolveApproval({
    required String approvalId,
    required String decision,
  }) async {
    if (failResolve) {
      throw Exception('Server rejected action');
    }
    return {'status': 'ok', 'id': approvalId, 'decision': decision};
  }
}

void main() {
  group('TodayFeedData model & TodayScreen', () {
    test('parses JSON response accurately', () {
      final data = TodayFeedData.fromJson({
        'summary': {
          'leaks_caught_mtd_inr': 6050,
          'pending_count': 1,
          'active_trucks': 4,
          'total_trucks': 6,
          'briefing_audio_url': null,
          'briefing_preview_text':
              'Aaj 4 gaadiyaan chal rahi hain, 1 item action par hai.',
        },
        'action_cards': [
          {
            'id': 'card-1',
            'card_type': 'FUEL_LEAK',
            'title': 'HR55 AB 1422 • Ramesh • ₹4,850',
            'explanation': 'Receipt GPS location mismatches truck telemetry.',
            'rupee_impact': 4850,
            'evidence_url': null,
            'driver_phone': '+919876543210',
          },
        ],
        'active_trips_preview': [
          {
            'trip_id': '12',
            'vehicle_number': 'HR55 AB 1422',
            'route_label': 'Dehradun → Delhi',
            'status_pill': 'Bill Pending',
          },
        ],
      });

      expect(data.summary.leaksCaughtMtdInr, 6050);
      expect(data.summary.pendingCount, 1);
      expect(data.summary.activeTrucks, 4);
      expect(data.summary.totalTrucks, 6);
      expect(data.actionCards.length, 1);
      expect(data.actionCards.first.cardType, 'FUEL_LEAK');
      expect(data.activeTripsPreview.first.statusPill, 'Bill Pending');
    });

    testWidgets('renders empty state when no action cards exist',
        (WidgetTester tester) async {
      final repo = _FakeTodayRepository(
        feed: const TodayFeedData(
          summary: TodaySummary(
            leaksCaughtMtdInr: 0,
            pendingCount: 0,
            activeTrucks: 2,
            totalTrucks: 5,
            briefingPreviewText: 'Aaj sab clear hai.',
          ),
          actionCards: [],
          activeTripsPreview: [],
        ),
      );

      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            todayRepositoryProvider.overrideWithValue(repo),
          ],
          child: MaterialApp(
            theme: AppTheme.lightTheme,
            home: const TodayScreen(),
          ),
        ),
      );
      await tester.pumpAndSettle();

      expect(
        find.text('All clear. No cash leaks or pending bills right now.'),
        findsOneWidget,
      );
      expect(find.text('2/5'), findsOneWidget);
    });

    testWidgets('optimistically removes card and rolls back on failure',
        (WidgetTester tester) async {
      final repo = _FakeTodayRepository(
        failResolve: true,
        feed: const TodayFeedData(
          summary: TodaySummary(
            leaksCaughtMtdInr: 1200,
            pendingCount: 1,
            activeTrucks: 1,
            totalTrucks: 3,
            briefingPreviewText: '1 bill pending.',
          ),
          actionCards: [
            TodayActionCard(
              id: 'c1',
              cardType: 'FUEL_LEAK',
              title: 'HR55 AB 1422 • Ramesh • ₹4,850',
              explanation: 'Claimed 55L exceeds expected 38L.',
              rupeeImpact: 4850,
            ),
          ],
          activeTripsPreview: [
            ActiveTripPreview(
              tripId: '99',
              vehicleNumber: 'HR55 AB 1422',
              routeLabel: 'Dehradun → Delhi',
              statusPill: 'Bill Pending',
            ),
          ],
        ),
      );

      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            todayRepositoryProvider.overrideWithValue(repo),
          ],
          child: MaterialApp(
            theme: AppTheme.lightTheme,
            home: const TodayScreen(),
          ),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.text('HR55 AB 1422 • Ramesh • ₹4,850'), findsNWidgets(1));
      await tester.tap(find.text('Approve'));
      await tester.pumpAndSettle();

      // Rolled back on error + SnackBar shown
      expect(find.text('HR55 AB 1422 • Ramesh • ₹4,850'), findsOneWidget);
      expect(find.textContaining('Action failed:'), findsOneWidget);
    });

    testWidgets(
        'morning audio play strip transitions Loading -> Playing -> Paused cleanly',
        (WidgetTester tester) async {
      final audioCompleter = Completer<Uint8List>();
      final fakeAudioPlayer = _FakeBriefingAudioPlayer();
      final repo = _FakeTodayRepository(
        pendingAudioCompleter: audioCompleter,
        feed: const TodayFeedData(
          summary: TodaySummary(
            leaksCaughtMtdInr: 4850,
            pendingCount: 1,
            activeTrucks: 3,
            totalTrucks: 5,
            briefingAudioUrl: '/api/v1/copilot/morning-briefing/audio?lang=hinglish',
            briefingPreviewText: 'Aaj 3 gaadiyaan chal rahi hain.',
          ),
          actionCards: [],
          activeTripsPreview: [],
        ),
      );

      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            todayRepositoryProvider.overrideWithValue(repo),
          ],
          child: MaterialApp(
            theme: AppTheme.lightTheme,
            home: TodayScreen(audioPlayer: fakeAudioPlayer),
          ),
        ),
      );
      await tester.pumpAndSettle();

      // Idle -> tap Play -> Loading spinner shown
      expect(find.byIcon(Icons.play_arrow_rounded), findsOneWidget);
      await tester.tap(find.byKey(const Key('briefing_play_button')));
      await tester.pump();
      expect(find.byType(CircularProgressIndicator), findsOneWidget);

      // Complete audio fetch -> Playing (Pause icon shown)
      audioCompleter.complete(Uint8List.fromList([73, 68, 51, 9, 8]));
      await tester.pumpAndSettle();
      expect(find.byIcon(Icons.pause_rounded), findsOneWidget);
      expect(find.text('Playing Morning Brief...'), findsOneWidget);
      expect(fakeAudioPlayer.playCalls, 1);

      // Tap Pause -> Paused (Play icon shown)
      await tester.tap(find.byKey(const Key('briefing_play_button')));
      await tester.pumpAndSettle();
      expect(find.byIcon(Icons.play_arrow_rounded), findsOneWidget);
      expect(fakeAudioPlayer.pauseCalls, 1);

      await fakeAudioPlayer.dispose();
    });

    testWidgets(
        'falls back to _MorningBriefingSheet when audio fetch fails or briefingAudioUrl is null',
        (WidgetTester tester) async {
      final repoNull = _FakeTodayRepository(
        todayScript: 'Namaste! Aaj koi pending bill nahi hai.',
        feed: const TodayFeedData(
          summary: TodaySummary(
            leaksCaughtMtdInr: 0,
            pendingCount: 0,
            activeTrucks: 2,
            totalTrucks: 5,
            briefingAudioUrl: null,
            briefingPreviewText: 'Aaj sab clear hai.',
          ),
          actionCards: [],
          activeTripsPreview: [],
        ),
      );

      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            todayRepositoryProvider.overrideWithValue(repoNull),
          ],
          child: MaterialApp(
            theme: AppTheme.lightTheme,
            home: TodayScreen(audioPlayer: _FakeBriefingAudioPlayer()),
          ),
        ),
      );
      await tester.pumpAndSettle();

      await tester.tap(find.byKey(const Key('briefing_play_button')));
      await tester.pumpAndSettle();

      expect(
        find.text('Audio unavailable right now — showing text briefing'),
        findsOneWidget,
      );
      expect(find.text('Namaste! Aaj koi pending bill nahi hai.'), findsOneWidget);
      expect(find.text('Open Vahan Copilot'), findsOneWidget);
    });

    testWidgets(
        'falls back to _MorningBriefingSheet when audio fetch throws error',
        (WidgetTester tester) async {
      final repoFail = _FakeTodayRepository(
        failAudio: true,
        todayScript: 'Namaste! Audio fail hone par text brief.',
        feed: const TodayFeedData(
          summary: TodaySummary(
            leaksCaughtMtdInr: 500,
            pendingCount: 1,
            activeTrucks: 2,
            totalTrucks: 4,
            briefingAudioUrl: '/api/v1/copilot/morning-briefing/audio?lang=hinglish',
            briefingPreviewText: 'Aaj 2 gaadiyaan chal rahi hain.',
          ),
          actionCards: [],
          activeTripsPreview: [],
        ),
      );

      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            todayRepositoryProvider.overrideWithValue(repoFail),
          ],
          child: MaterialApp(
            theme: AppTheme.lightTheme,
            home: TodayScreen(audioPlayer: _FakeBriefingAudioPlayer()),
          ),
        ),
      );
      await tester.pumpAndSettle();

      await tester.tap(find.byKey(const Key('briefing_play_button')));
      await tester.pumpAndSettle();

      expect(
        find.text('Audio unavailable right now — showing text briefing'),
        findsOneWidget,
      );
      expect(
        find.text('Namaste! Audio fail hone par text brief.'),
        findsOneWidget,
      );
      expect(find.text('Open Vahan Copilot'), findsOneWidget);
    });
  });
}

class _FakeBriefingAudioPlayer implements BriefingAudioPlayer {
  final StreamController<bool> _playingController =
      StreamController<bool>.broadcast();
  final StreamController<void> _completedController =
      StreamController<void>.broadcast();
  int playCalls = 0;
  int pauseCalls = 0;

  @override
  Stream<bool> get playingStream => _playingController.stream;

  @override
  Stream<void> get completedStream => _completedController.stream;

  @override
  Future<void> loadBytes(Uint8List bytes) async {}

  @override
  Future<void> play() async {
    playCalls += 1;
    _playingController.add(true);
  }

  @override
  Future<void> pause() async {
    pauseCalls += 1;
    _playingController.add(false);
  }

  @override
  Future<void> dispose() async {
    await _playingController.close();
    await _completedController.close();
  }
}
