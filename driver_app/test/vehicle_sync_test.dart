import 'dart:async';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:fleetguard_driver/app.dart';
import 'package:fleetguard_driver/core/routing/app_router.dart';
import 'package:fleetguard_driver/features/dashboard/presentation/providers/dashboard_providers.dart';
import 'package:fleetguard_driver/features/auth/data/auth_repository.dart';

class MockAuthRepository extends AuthRepository {
  MockAuthRepository(super.apiClient);

  String? _currentVehicle = 'Vehicle A';
  int assignedVehicleRequests = 0;

  void adminSetsVehicle(String? vehicle) {
    _currentVehicle = vehicle;
  }

  @override
  Future<Map<String, dynamic>> getAssignedVehicle() async {
    assignedVehicleRequests++;
    if (_currentVehicle == null) {
      throw Exception('No vehicle allocated');
    }
    return {'registration_number': _currentVehicle, 'make': 'TestMake', 'model': 'TestModel'};
  }
}

class VehicleProviderProbe extends ConsumerWidget {
  const VehicleProviderProbe({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return Scaffold(
      body: Center(
        child: ref
            .watch(assignedVehicleProvider)
            .when(
              data: (vehicle) => Text(vehicle['registration_number'] as String),
              error: (error, _) => Text('Error: $error'),
              loading: () => const Text('Loading vehicle'),
            ),
      ),
    );
  }
}

void main() {
  testWidgets('Vehicle Synchronization on Resume', (tester) async {
    final mockRepo = MockAuthRepository(Dio());
    final syncCompleter = Completer<bool>();
    var profileSyncCalls = 0;
    final router = GoRouter(
      initialLocation: '/vehicle',
      routes: [GoRoute(path: '/vehicle', builder: (_, _) => const VehicleProviderProbe())],
    );

    final container = ProviderContainer(
      overrides: [
        authRepositoryProvider.overrideWithValue(mockRepo),
        appRouterProvider.overrideWithValue(router),
        appResumeProfileSyncProvider.overrideWith((ref) {
          return () {
            profileSyncCalls++;
            return profileSyncCalls == 1 ? Future.value(false) : syncCompleter.future;
          };
        }),
      ],
    );
    addTearDown(container.dispose);

    await tester.pumpWidget(UncontrolledProviderScope(container: container, child: const FleetGuardDriverApp()));
    await tester.pumpAndSettle();
    expect(find.text('Vehicle A'), findsOneWidget);
    expect(mockRepo.assignedVehicleRequests, 1);

    mockRepo.adminSetsVehicle('Vehicle B');
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await tester.pumpAndSettle();
    expect(profileSyncCalls, 1);
    expect(mockRepo.assignedVehicleRequests, 1);
    expect(find.text('Vehicle A'), findsOneWidget);

    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await tester.pump();
    expect(profileSyncCalls, 2);
    expect(find.text('Vehicle A'), findsOneWidget);

    syncCompleter.complete(true);
    await tester.pumpAndSettle();
    expect(find.text('Vehicle B'), findsOneWidget);
    expect(profileSyncCalls, 2);
    expect(mockRepo.assignedVehicleRequests, 2);
  });
}
