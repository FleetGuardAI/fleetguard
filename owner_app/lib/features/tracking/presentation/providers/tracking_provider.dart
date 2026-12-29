import 'dart:async';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../../core/services/owner_realtime_service.dart';
import '../../data/tracking_repository.dart';

/// Merge a live WS or REST location snapshot into the fleet location map while:
/// 1) Preserving metadata (vehicleId, vehicleRegistration, dutyStatus) when omitted on WS deltas
/// 2) Preventing older/stale REST timestamps from overwriting newer WS positions
/// 3) Rejecting future timestamps (> now + 2m)
void mergeLiveLocationUpdate(
  Map<int, LiveDriverLocation> locationsMap,
  LiveDriverLocation incoming, {
  DateTime? nowUtc,
}) {
  if (incoming.driverId <= 0) return;
  final ref = nowUtc ?? DateTime.now().toUtc();
  if (incoming.isFutureTimestamp(ref)) return;

  final existing = locationsMap[incoming.driverId];
  if (existing == null) {
    locationsMap[incoming.driverId] = incoming;
    return;
  }
  locationsMap[incoming.driverId] = existing.mergeWith(incoming);
}

/// Shared live fleet location stream powered by REST + OwnerRealtimeService WS events.
/// Eliminates duplicate WebSocket connections and respects foreground lifecycle.
final fleetLocationsProvider =
    StreamProvider.autoDispose<List<LiveDriverLocation>>((ref) async* {
  final repository = ref.watch(trackingRepositoryProvider);
  final realtime = ref.watch(ownerRealtimeServiceProvider);

  final initialLocations = await repository.getFleetLiveLocations();
  yield initialLocations;

  final locationsMap = <int, LiveDriverLocation>{
    for (final loc in initialLocations) loc.driverId: loc,
  };

  final controller = StreamController<List<LiveDriverLocation>>();

  final wsSub = realtime.events.listen((msg) {
    final type = (msg['event'] ?? msg['type'] ?? '').toString().toLowerCase();
    if (type == 'location_update') {
      final updatedLoc = LiveDriverLocation.fromJson(msg);
      if (updatedLoc.driverId > 0 && !updatedLoc.isFutureTimestamp()) {
        mergeLiveLocationUpdate(locationsMap, updatedLoc);
        if (!controller.isClosed) {
          controller.add(locationsMap.values.toList());
        }
      }
    }
  });

  // Fallback periodic refresh ONLY while app is foregrounded
  final pollTimer = Timer.periodic(const Duration(seconds: 25), (_) async {
    if (!ref.read(ownerAppForegroundProvider)) return;
    try {
      final fresh = await repository.getFleetLiveLocations();
      for (final loc in fresh) {
        mergeLiveLocationUpdate(locationsMap, loc);
      }
      if (!controller.isClosed) {
        controller.add(locationsMap.values.toList());
      }
    } catch (_) {}
  });

  ref.onDispose(() {
    wsSub.cancel();
    pollTimer.cancel();
    controller.close();
  });

  await for (final list in controller.stream) {
    yield list;
  }
});
