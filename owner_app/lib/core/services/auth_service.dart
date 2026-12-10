import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../network/api_client.dart';
import '../router/app_router.dart';
import '../storage/offline_cache_service.dart';
import '../storage/secure_storage.dart';

final authServiceProvider = Provider<AuthService>((ref) {
  return AuthService(ref);
});

class AuthForbiddenDriverException implements Exception {
  final String message;
  const AuthForbiddenDriverException([
    this.message = 'Driver accounts must use the THE VAHAN Driver App.',
  ]);
  @override
  String toString() => message;
}

class UserProfile {
  final int id;
  final String fullName;
  final String role;
  final String userType;
  final String? roleName;
  final String? departmentName;
  final String? email;
  final String? phone;
  final String? companyId;
  final String? companyName;
  final List<String> allowedPlatforms;
  final Set<String> permissions;
  final String accountStatus;

  const UserProfile({
    required this.id,
    required this.fullName,
    required this.role,
    this.userType = 'OWNER',
    this.roleName,
    this.departmentName,
    this.email,
    this.phone,
    this.companyId,
    this.companyName,
    this.allowedPlatforms = const [],
    this.permissions = const {},
    this.accountStatus = 'ACTIVE',
  });

  bool get isDriver {
    return role.toUpperCase() == 'DRIVER' || userType.toUpperCase() == 'DRIVER';
  }

  bool get isOwnerOrAdmin {
    const elevated = {'COMPANY_ADMIN', 'ADMIN', 'SUPER_ADMIN', 'OWNER'};
    return elevated.contains(role.toUpperCase()) ||
        userType.toUpperCase() == 'OWNER' ||
        userType.toUpperCase() == 'SUPER_ADMIN';
  }

  bool hasPermission(String permission) {
    if (role.toUpperCase() == 'SUPER_ADMIN' ||
        role.toUpperCase() == 'COMPANY_ADMIN' ||
        userType.toUpperCase() == 'OWNER') {
      return true;
    }
    return permissions.contains(permission);
  }

  bool hasAnyPermission(List<String> codes) {
    for (final c in codes) {
      if (hasPermission(c)) return true;
    }
    return false;
  }

  factory UserProfile.fromJson(Map<String, dynamic> json) {
    final userObj = json['user'] is Map
        ? Map<String, dynamic>.from(json['user'] as Map)
        : json;
    final companyObj = json['company'] is Map
        ? Map<String, dynamic>.from(json['company'] as Map)
        : null;

    final rawPerms = (json['permissions'] as List?) ??
        (userObj['permissions'] as List?) ??
        const [];
    final rawPlatforms = (json['allowed_platforms'] as List?) ??
        (userObj['allowed_platforms'] as List?) ??
        const [];

    final cid = (userObj['company_id'] ?? companyObj?['id'] ?? json['company_id'])
        ?.toString();

    return UserProfile(
      id: (userObj['id'] as num?)?.toInt() ?? 0,
      fullName: (userObj['full_name'] ??
              userObj['name'] ??
              companyObj?['owner_name'] ??
              'Owner')
          .toString(),
      role: (json['role'] ?? userObj['role'] ?? 'COMPANY_ADMIN').toString(),
      userType:
          (json['user_type'] ?? userObj['user_type'] ?? 'OWNER').toString(),
      roleName: json['role_name']?.toString(),
      departmentName: json['department_name']?.toString(),
      email: userObj['email']?.toString(),
      phone: (userObj['mobile_number'] ?? userObj['phone_number'])?.toString(),
      companyId: cid,
      companyName:
          (companyObj?['company_name'] ?? companyObj?['name'] ?? json['company_name'])
              ?.toString(),
      allowedPlatforms: rawPlatforms.map((e) => e.toString()).toList(),
      permissions: rawPerms.map((e) => e.toString()).toSet(),
      accountStatus:
          (json['account_status'] ?? userObj['account_status'] ?? 'ACTIVE')
              .toString(),
    );
  }

  Map<String, dynamic> toJson() => {
        'user': {
          'id': id,
          'full_name': fullName,
          'role': role,
          'user_type': userType,
          'email': email,
          'mobile_number': phone,
          'company_id': companyId != null ? int.tryParse(companyId!) : null,
          'account_status': accountStatus,
        },
        'company': {
          'id': companyId != null ? int.tryParse(companyId!) : null,
          'company_name': companyName,
        },
        'role': role,
        'user_type': userType,
        'role_name': roleName,
        'department_name': departmentName,
        'allowed_platforms': allowedPlatforms,
        'permissions': permissions.toList(),
        'account_status': accountStatus,
      };
}

final userProfileProvider = FutureProvider<UserProfile?>((ref) async {
  final isLoggedIn = ref.watch(authStateProvider);
  if (!isLoggedIn) return null;

  final cache = ref.read(offlineCacheServiceProvider);
  final storedCompanyId = await SecureStorage.getCompanyId();

  try {
    final response =
        await ref.read(apiClientProvider).dio.get('/api/v1/auth/me');
    final data = response.data is Map
        ? Map<String, dynamic>.from(response.data as Map)
        : <String, dynamic>{};
    final profile = UserProfile.fromJson(data);

    if (profile.isDriver) {
      await SecureStorage.clearAll();
      await cache.clearAllCaches();
      ref.read(authStateProvider.notifier).state = false;
      throw const AuthForbiddenDriverException();
    }

    if (profile.companyId != null && int.tryParse(profile.companyId!) != null) {
      await SecureStorage.setCompanyId(int.parse(profile.companyId!));
    }
    await cache.writeJson(
      'me_profile',
      profile.toJson(),
      companyId: storedCompanyId ?? int.tryParse(profile.companyId ?? ''),
    );
    return profile;
  } catch (e) {
    if (e is AuthForbiddenDriverException) rethrow;
    final apiErr = ApiException.fromDio(e);
    if (apiErr.isAuthError || apiErr.isForbidden) {
      await SecureStorage.clearAuth();
      ref.read(authStateProvider.notifier).state = false;
      return null;
    }
    // Network / offline fallback to verified cached profile
    final cached = await cache.readJson('me_profile', companyId: storedCompanyId);
    if (cached != null && cached.data is Map) {
      final profile =
          UserProfile.fromJson(Map<String, dynamic>.from(cached.data as Map));
      if (!profile.isDriver) {
        return profile;
      }
    }
    rethrow;
  }
});

class AuthService {
  final Ref _ref;

  AuthService(this._ref);

  Future<void> persistLoginTokens(Map<String, dynamic> payload) async {
    final accessToken = payload['access_token']?.toString();
    final refreshToken = payload['refresh_token']?.toString();
    if (accessToken == null || accessToken.isEmpty) {
      throw const ApiException(message: 'Login response did not include access_token');
    }
    await SecureStorage.setAccessToken(accessToken);
    if (refreshToken != null && refreshToken.isNotEmpty) {
      await SecureStorage.setRefreshToken(refreshToken);
    }
    final userObj = payload['user'] is Map
        ? Map<String, dynamic>.from(payload['user'] as Map)
        : const <String, dynamic>{};
    final cid = payload['company_id'] ?? userObj['company_id'];
    final uid = payload['user_id'] ?? userObj['id'];
    if (cid != null && int.tryParse(cid.toString()) != null) {
      await SecureStorage.setCompanyId(int.parse(cid.toString()));
    }
    if (uid != null && int.tryParse(uid.toString()) != null) {
      await SecureStorage.setUserId(int.parse(uid.toString()));
    }

    // Immediately verify identity & non-driver policy via /auth/me
    final meRes = await _ref.read(apiClientProvider).dio.get('/api/v1/auth/me');
    final profile =
        UserProfile.fromJson(Map<String, dynamic>.from(meRes.data as Map));
    if (profile.isDriver) {
      await SecureStorage.clearAll();
      throw const AuthForbiddenDriverException();
    }
    if (profile.companyId != null && int.tryParse(profile.companyId!) != null) {
      await SecureStorage.setCompanyId(int.parse(profile.companyId!));
    }
    await _ref.read(offlineCacheServiceProvider).writeJson(
          'me_profile',
          profile.toJson(),
          companyId: int.tryParse(profile.companyId ?? ''),
        );
    _ref.invalidate(userProfileProvider);
    _ref.read(authStateProvider.notifier).state = true;
  }

  Future<void> logout() async {
    try {
      final token = await SecureStorage.getAccessToken();
      if (token != null && token.isNotEmpty) {
        await _ref.read(apiClientProvider).dio.post('/api/v1/auth/logout');
      }
    } catch (_) {}

    await _ref.read(offlineCacheServiceProvider).clearAllCaches();
    await SecureStorage.clearAll();
    _ref.invalidate(userProfileProvider);
    _ref.read(authStateProvider.notifier).state = false;
  }
}
