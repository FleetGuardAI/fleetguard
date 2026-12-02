import 'package:flutter_test/flutter_test.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:fleetguard_driver/features/dashboard/presentation/providers/dashboard_providers.dart';
import 'package:fleetguard_driver/features/auth/data/auth_repository.dart';

class MockAuthRepository extends AuthRepository {
  MockAuthRepository(super.apiClient);

  String? _currentVehicle = 'Vehicle A';

  void adminSetsVehicle(String? vehicle) {
    _currentVehicle = vehicle;
  }

  @override
  Future<Map<String, dynamic>> getAssignedVehicle() async {
    if (_currentVehicle == null) {
      throw Exception('No vehicle allocated');
    }
    return {
      'registration_number': _currentVehicle,
      'make': 'TestMake',
      'model': 'TestModel',
    };
  }
}

void main() {
  test('Vehicle Synchronization on Resume', () async {
    final mockRepo = MockAuthRepository(null as dynamic);

    final container = ProviderContainer(
      overrides: [
        authRepositoryProvider.overrideWithValue(mockRepo),
      ],
    );
    addTearDown(container.dispose);

    final firstFetch = await container.read(assignedVehicleProvider.future);
    expect(firstFetch['registration_number'], 'Vehicle A');

    mockRepo.adminSetsVehicle('Vehicle B');
    container.invalidate(assignedVehicleProvider);

    final secondFetch = await container.read(assignedVehicleProvider.future);
    expect(secondFetch['registration_number'], 'Vehicle B');

    mockRepo.adminSetsVehicle(null);
    container.invalidate(assignedVehicleProvider);

    expect(
      () async => await container.read(assignedVehicleProvider.future),
      throwsException,
    );
  });
}
