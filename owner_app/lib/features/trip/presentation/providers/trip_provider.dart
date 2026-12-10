import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../../core/services/owner_realtime_service.dart';
import '../../data/trip_repository.dart';

final tripSearchProvider = StateProvider<String>((ref) => '');
final tripStatusProvider = StateProvider<String>((ref) => 'ALL');

final fleetTripsProvider =
    StreamProvider.autoDispose<List<OwnerTrip>>((ref) async* {
  final repo = ref.watch(ownerTripRepositoryProvider);
  final search = ref.watch(tripSearchProvider);
  final status = ref.watch(tripStatusProvider);

  yield await repo.getFleetTrips(search: search, status: status);

  while (true) {
    await Future.delayed(const Duration(seconds: 15));
    if (!ref.read(ownerAppForegroundProvider)) continue;
    try {
      yield await repo.getFleetTrips(search: search, status: status);
    } catch (_) {
      continue;
    }
  }
});
