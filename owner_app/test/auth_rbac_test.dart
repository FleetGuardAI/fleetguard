import 'package:flutter_test/flutter_test.dart';
import 'package:fleetguard_owner/core/services/auth_service.dart';

void main() {
  group('UserProfile & RBAC Isolation', () {
    test('rejects driver accounts via isDriver guard', () {
      final profile = UserProfile.fromJson({
        'user': {
          'id': 42,
          'full_name': 'Ravi Driver',
          'role': 'DRIVER',
          'user_type': 'DRIVER',
          'company_id': 7,
          'allowed_platforms': ['DRIVER_APP'],
        },
        'company': {'id': 7, 'company_name': 'Vahan Freight'},
        'role': 'DRIVER',
        'user_type': 'DRIVER',
        'permissions': [],
      });

      expect(profile.isDriver, isTrue);
      expect(profile.isOwnerOrAdmin, isFalse);
      expect(profile.hasPermission('users.manage'), isFalse);
    });

    test('grants owner full company permissions', () {
      final profile = UserProfile.fromJson({
        'user': {
          'id': 1,
          'full_name': 'Aarav Owner',
          'role': 'COMPANY_ADMIN',
          'user_type': 'OWNER',
          'company_id': 7,
          'allowed_platforms': ['OWNER_WEB', 'OWNER_APP'],
        },
        'company': {'id': 7, 'company_name': 'Vahan Freight'},
        'role': 'COMPANY_ADMIN',
        'user_type': 'OWNER',
        'permissions': ['dashboard.view'],
      });

      expect(profile.isDriver, isFalse);
      expect(profile.isOwnerOrAdmin, isTrue);
      expect(profile.companyName, 'Vahan Freight');
      expect(profile.hasPermission('payments.approve'), isTrue);
    });

    test('enforces granular permissions for staff employees', () {
      final dispatcher = UserProfile.fromJson({
        'user': {
          'id': 12,
          'full_name': 'Meera Dispatcher',
          'role': 'DISPATCHER',
          'user_type': 'EMPLOYEE',
          'company_id': 7,
        },
        'company': {'id': 7, 'company_name': 'Vahan Freight'},
        'role': 'DISPATCHER',
        'user_type': 'EMPLOYEE',
        'permissions': ['trips.view', 'trips.create', 'trips.assign'],
      });

      expect(dispatcher.isDriver, isFalse);
      expect(dispatcher.isOwnerOrAdmin, isFalse);
      expect(dispatcher.hasPermission('trips.assign'), isTrue);
      expect(dispatcher.hasPermission('payments.approve'), isFalse);
      expect(dispatcher.hasAnyPermission(['users.manage', 'trips.create']), isTrue);
      expect(dispatcher.hasAnyPermission(['users.manage', 'payments.approve']), isFalse);
    });
  });
}
