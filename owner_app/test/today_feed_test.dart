import 'dart:async';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:fleetguard_owner/core/services/owner_realtime_service.dart';
import 'package:fleetguard_owner/core/storage/offline_cache_service.dart';
import 'package:fleetguard_owner/core/theme/app_theme.dart';
import 'package:fleetguard_owner/features/navigation/presentation/screens/scaffold_with_nav_bar.dart';
import 'package:fleetguard_owner/features/notifications/presentation/screens/notifications_screen.dart';
import 'package:fleetguard_owner/features/today/data/today_repository.dart';
import 'package:fleetguard_owner/features/today/models/today_feed_models.dart';
import 'package:fleetguard_owner/features/today/state/today_feed_provider.dart';
import 'package:fleetguard_owner/features/today/ui/today_screen.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

class _FakeOwnerRealtimeService extends OwnerRealtimeService {
  _FakeOwnerRealtimeService(super.ref);

  @override
  Future<void> start() async {}

  @override
  Future<void> resetAndReconnect() async {}

  @override
  void stop() {}
}

class _FakeTodayRepository extends TodayRepository {
  TodayFeedData feed;
  bool failResolve;
  bool failAudio;
  Completer<Uint8List>? pendingAudioCompleter;
  String? todayScript;
  List<Map<String, dynamic>> briefingItems;
  int briefingDetailsCalls = 0;

  _FakeTodayRepository({
    required this.feed,
    this.failResolve = false,
    this.failAudio = false,
    this.pendingAudioCompleter,
    this.todayScript,
    this.briefingItems = const [],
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
    briefingDetailsCalls += 1;
    return {
      'headline': feed.summary.briefingPreviewText,
      if (todayScript != null) 'today_script': todayScript,
      'items': briefingItems,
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

  Map<String, dynamic>? lastRenewPayload;

  @override
  Future<Map<String, dynamic>> renewVehicleCompliance({
    required int vehicleId,
    required String docType,
    required String newExpiryDate,
    String? stagedUploadId,
  }) async {
    lastRenewPayload = {
      'vehicle_id': vehicleId,
      'doc_type': docType,
      'new_expiry_date': newExpiryDate,
      if (stagedUploadId != null) 'staged_upload_id': stagedUploadId,
    };
    return {'status': 'ok'};
  }

  @override
  Future<Map<String, dynamic>> snoozeComplianceAlert({
    required String alertId,
    int days = 3,
  }) async {
    return {'status': 'ok', 'id': alertId};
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
        find.text(
          'All urgent diesel bills, GPS dropouts, and compliance alerts are resolved.',
        ),
        findsOneWidget,
      );
      expect(find.text('2 / 5'), findsOneWidget);
    });

    testWidgets('optimistically removes card and rolls back on failure',
        (WidgetTester tester) async {
      tester.view.physicalSize = const Size(430, 1200);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);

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

      expect(find.text('HR55 AB 1422 • Ramesh • ₹4,850'), findsAtLeastNWidgets(1));
      await tester.ensureVisible(find.text('Approve'));
      await tester.tap(find.text('Approve'));
      await tester.pumpAndSettle();

      // Rolled back on error + SnackBar shown
      expect(find.text('HR55 AB 1422 • Ramesh • ₹4,850'), findsAtLeastNWidgets(1));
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

      // Complete audio fetch -> Playing (Pause icon shown; pump frames because equalizer animates continuously)
      audioCompleter.complete(Uint8List.fromList([73, 68, 51, 9, 8]));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 250));
      expect(find.byIcon(Icons.pause_rounded), findsOneWidget);
      expect(find.text('Playing morning brief'), findsOneWidget);
      expect(fakeAudioPlayer.playCalls, 1);

      // Tap Pause -> Paused (Play icon shown)
      await tester.tap(find.byKey(const Key('briefing_play_button')));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 250));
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

    testWidgets(
        'tapping inside MorningBriefingSheet and loading audio keep delay alert cards visible',
        (WidgetTester tester) async {
      final audioCompleter = Completer<Uint8List>();
      final fakeAudioPlayer = _FakeBriefingAudioPlayer();
      addTearDown(fakeAudioPlayer.dispose);

      final repo = _FakeTodayRepository(
        pendingAudioCompleter: audioCompleter,
        todayScript: '2 delayed trips need attention today.',
        briefingItems: const [
          {
            'title': 'Arrival Delayed',
            'summary': 'HR55 AB 1422 delayed by 45 mins near Manesar.',
          },
          {
            'title': 'Dispatch Delay',
            'summary': 'DL01 XY 9988 awaiting loading confirmation.',
          },
        ],
        feed: const TodayFeedData(
          summary: TodaySummary(
            leaksCaughtMtdInr: 4850,
            pendingCount: 2,
            activeTrucks: 3,
            totalTrucks: 5,
            briefingAudioUrl: '/api/v1/copilot/morning-briefing/audio?lang=hinglish',
            briefingPreviewText: '2 delayed trips need attention today.',
          ),
          actionCards: [],
          activeTripsPreview: [],
        ),
      );

      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            todayRepositoryProvider.overrideWithValue(repo),
            unreadNotificationsCountProvider.overrideWith((ref) async => 0),
          ],
          child: MaterialApp(
            theme: AppTheme.lightTheme,
            home: TodayScreen(audioPlayer: fakeAudioPlayer),
          ),
        ),
      );
      await tester.pumpAndSettle();

      await tester.tap(find.byKey(const Key('briefing_read_button')));
      await tester.pumpAndSettle();

      expect(find.text('Arrival Delayed'), findsOneWidget);
      expect(find.text('Dispatch Delay'), findsOneWidget);
      expect(
        find.byKey(const Key('briefing_content_loading_indicator')),
        findsNothing,
      );
      expect(repo.briefingDetailsCalls, 1);

      // Tapping inside the sheet must not recreate the Future or wipe cards.
      await tester.tap(find.text('Arrival Delayed'));
      await tester.pumpAndSettle();
      expect(find.text('Arrival Delayed'), findsOneWidget);
      expect(find.text('Dispatch Delay'), findsOneWidget);
      expect(repo.briefingDetailsCalls, 1);

      // Triggering audio loading shows feedback on the audio header only,
      // while keeping all delay alert cards visible.
      await tester.tap(find.byKey(const Key('briefing_sheet_audio_button')));
      await tester.pump();
      expect(
        find.descendant(
          of: find.byKey(const Key('briefing_sheet_audio_button')),
          matching: find.byType(CircularProgressIndicator),
        ),
        findsOneWidget,
      );
      expect(
        find.byKey(const Key('briefing_content_loading_indicator')),
        findsNothing,
      );
      expect(find.text('Arrival Delayed'), findsOneWidget);
      expect(find.text('Dispatch Delay'), findsOneWidget);

      // Parent/socket state update while sheet is open must preserve cards.
      final container = ProviderScope.containerOf(
        tester.element(find.byType(TodayScreen)),
      );
      container.read(ownerConnectionLostProvider.notifier).state = true;
      await tester.pump();
      container.read(ownerConnectionLostProvider.notifier).state = false;
      await container.read(todayFeedProvider.notifier).refreshSilent();
      await tester.pump();
      expect(find.text('Arrival Delayed'), findsOneWidget);
      expect(find.text('Dispatch Delay'), findsOneWidget);
      expect(repo.briefingDetailsCalls, 1);

      audioCompleter.complete(Uint8List.fromList([73, 68, 51, 9, 8]));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 250));
      expect(find.text('Arrival Delayed'), findsOneWidget);
      expect(find.text('Dispatch Delay'), findsOneWidget);
    });

    testWidgets('connection-interrupted banner respects top safe-area insets',
        (WidgetTester tester) async {
      tester.view.devicePixelRatio = 1.0;
      tester.view.physicalSize = const Size(400, 800);
      tester.view.padding = const FakeViewPadding(top: 48);
      addTearDown(tester.view.reset);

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

      final router = GoRouter(
        initialLocation: '/today',
        routes: [
          ShellRoute(
            builder: (_, __, child) => ScaffoldWithNavBar(child: child),
            routes: [
              GoRoute(
                path: '/today',
                builder: (_, __) => const TodayScreen(),
              ),
            ],
          ),
        ],
      );
      addTearDown(router.dispose);

      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            todayRepositoryProvider.overrideWithValue(repo),
            ownerRealtimeServiceProvider.overrideWith(
              (ref) => _FakeOwnerRealtimeService(ref),
            ),
            ownerConnectionLostProvider.overrideWith((ref) => true),
            unreadNotificationsCountProvider.overrideWith((ref) async => 0),
          ],
          child: MaterialApp.router(
            theme: AppTheme.lightTheme,
            routerConfig: router,
          ),
        ),
      );
      await tester.pumpAndSettle();

      final bannerFinder = find.byType(MaterialBanner);
      final bannerTextFinder =
          find.text('Live fleet connection interrupted. Reconnecting...');
      final retryFinder = find.text('Retry');

      expect(bannerFinder, findsOneWidget);
      expect(bannerTextFinder, findsOneWidget);
      expect(retryFinder, findsOneWidget);

      expect(tester.getTopLeft(bannerFinder).dy, greaterThanOrEqualTo(48.0));
      expect(tester.getTopLeft(bannerTextFinder).dy, greaterThanOrEqualTo(48.0));
      expect(tester.getTopLeft(retryFinder).dy, greaterThanOrEqualTo(48.0));
    });

    testWidgets(
        'opening Morning Brief sheet hides floating Vahan FAB so CTA never overlaps',
        (WidgetTester tester) async {
      final repo = _FakeTodayRepository(
        todayScript: 'Fleet summary ready.',
        briefingItems: const [
          {
            'title': 'Arrival Delayed',
            'summary': 'HR55 AB 1422 delayed by 45 mins.',
          },
        ],
        feed: const TodayFeedData(
          summary: TodaySummary(
            leaksCaughtMtdInr: 1000,
            pendingCount: 1,
            activeTrucks: 2,
            totalTrucks: 5,
            briefingPreviewText: 'Fleet summary ready.',
          ),
          actionCards: [],
          activeTripsPreview: [],
        ),
      );

      final router = GoRouter(
        initialLocation: '/today',
        routes: [
          ShellRoute(
            builder: (_, __, child) => ScaffoldWithNavBar(child: child),
            routes: [
              GoRoute(
                path: '/today',
                builder: (_, __) => const TodayScreen(),
              ),
            ],
          ),
        ],
      );
      addTearDown(router.dispose);

      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            todayRepositoryProvider.overrideWithValue(repo),
            ownerRealtimeServiceProvider.overrideWith(
              (ref) => _FakeOwnerRealtimeService(ref),
            ),
            unreadNotificationsCountProvider.overrideWith((ref) async => 0),
          ],
          child: MaterialApp.router(
            theme: AppTheme.lightTheme,
            routerConfig: router,
          ),
        ),
      );
      await tester.pumpAndSettle();

      // Docked Ask Vahan mic button is visible before opening the sheet.
      expect(find.byKey(const Key('docked_ask_vahan_button')), findsOneWidget);

      await tester.tap(find.byKey(const Key('briefing_read_button')));
      await tester.pumpAndSettle();

      // Sheet CTA is visible and docked Ask Vahan mic button is hidden (no overlap).
      expect(
        find.byKey(const Key('briefing_open_copilot_button')),
        findsOneWidget,
      );
      expect(find.text('Open Vahan Copilot'), findsOneWidget);
      expect(find.byKey(const Key('docked_ask_vahan_button')), findsNothing);

      // Dismissing the modal sheet restores the docked Ask Vahan mic button.
      await tester.tapAt(const Offset(10, 10));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('docked_ask_vahan_button')), findsOneWidget);
    });

    testWidgets(
        'COMPLIANCE_EXPIRY card renders in Today feed and Renew opens renewal sheet',
        (WidgetTester tester) async {
      tester.view.physicalSize = const Size(430, 1200);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);

      final repo = _FakeTodayRepository(
        feed: const TodayFeedData(
          summary: TodaySummary(
            leaksCaughtMtdInr: 0,
            pendingCount: 2,
            activeTrucks: 3,
            totalTrucks: 4,
            briefingAudioUrl: '/api/v1/copilot/morning-briefing/audio?lang=hinglish',
            briefingPreviewText:
                'Aaj 3 gaadiyaan chal rahi hain, 2 items action par hain. 1 gaadi ka Insurance expire hone wala hai.',
          ),
          actionCards: [
            TodayActionCard(
              id: 'compliance:alert-1',
              cardType: 'COMPLIANCE_EXPIRY',
              title: 'UP12AZ2390 • Insurance Renewal',
              explanation: 'Insurance for UP12AZ2390 expires in 2 days (2027-01-01).',
              rupeeImpact: 0,
              vehicleId: 101,
              docType: 'INSURANCE',
              expiryDate: '2027-01-01',
              daysRemaining: 2,
              severity: 'HIGH',
            ),
            TodayActionCard(
              id: 'compliance:alert-2',
              cardType: 'COMPLIANCE_EXPIRY',
              title: 'HR55AB1234 • PUC Renewal',
              explanation: 'PUC for HR55AB1234 expires in 10 days (2027-01-09).',
              rupeeImpact: 0,
              vehicleId: 102,
              docType: 'PUC',
              expiryDate: '2027-01-09',
              daysRemaining: 10,
              severity: 'MEDIUM',
            ),
          ],
          activeTripsPreview: [],
        ),
      );

      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            todayRepositoryProvider.overrideWithValue(repo),
            ownerRealtimeServiceProvider.overrideWith(
              (ref) => _FakeOwnerRealtimeService(ref),
            ),
            unreadNotificationsCountProvider.overrideWith((ref) async => 0),
          ],
          child: MaterialApp(
            theme: AppTheme.lightTheme,
            home: TodayScreen(audioPlayer: _FakeBriefingAudioPlayer()),
          ),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.text('UP12AZ2390 • Insurance Renewal'), findsOneWidget);
      expect(find.text('DUE IN 2 DAYS'), findsOneWidget);
      expect(find.text('HR55AB1234 • PUC Renewal'), findsOneWidget);
      expect(find.text('EXPIRING IN 10 DAYS'), findsOneWidget);

      await tester.ensureVisible(
        find.byKey(const Key('compliance_renew_btn_compliance:alert-1')),
      );
      await tester.tap(find.byKey(const Key('compliance_renew_btn_compliance:alert-1')));
      await tester.pumpAndSettle();

      expect(find.byKey(const Key('compliance_renew_sheet')), findsOneWidget);
      expect(find.byKey(const Key('compliance_renew_date_field')), findsOneWidget);
      expect(find.text('Upload New Document (Optional)'), findsOneWidget);
      expect(find.text('Save Renewal'), findsOneWidget);

      await tester.tap(find.byKey(const Key('compliance_save_renewal_btn')));
      await tester.pumpAndSettle();

      expect(repo.lastRenewPayload, isNotNull);
      expect(repo.lastRenewPayload!['vehicle_id'], 101);
      expect(repo.lastRenewPayload!['doc_type'], 'INSURANCE');
      expect(find.text('UP12AZ2390 • Insurance Renewal'), findsNothing);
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
  Stream<Duration> get positionStream => const Stream<Duration>.empty();

  @override
  Stream<Duration?> get durationStream => const Stream<Duration?>.empty();

  @override
  Future<void> seek(Duration position) async {}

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
