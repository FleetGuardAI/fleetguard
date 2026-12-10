import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../core/network/api_client.dart';
import '../../../core/storage/offline_cache_service.dart';
import '../../../core/storage/secure_storage.dart';

final dashboardRepositoryProvider = Provider<DashboardRepository>((ref) {
  final apiClient = ref.watch(apiClientProvider);
  final cache = ref.watch(offlineCacheServiceProvider);
  return DashboardRepository(apiClient.dio, cache);
});

class DashboardKPIs {
  final int totalVehicles;
  final int totalActiveTrucks;
  final int availableVehicles;
  final int maintenanceVehicles;
  final int totalDrivers;
  final int totalActiveDrivers;
  final int activeTrips;
  final int completedTrips;
  final int delayedTrips;
  final int gpsIssueVehicles;
  final int pendingExpensesCount;
  final double monthlyExpenses;
  final double monthlyRevenue;
  final double netProfit;
  final double outstandingPayments;
  final double driverAdvancesOutstanding;
  final int attentionRequired;
  final bool isFromCache;

  const DashboardKPIs({
    this.totalVehicles = 0,
    required this.totalActiveTrucks,
    this.availableVehicles = 0,
    this.maintenanceVehicles = 0,
    this.totalDrivers = 0,
    required this.totalActiveDrivers,
    required this.activeTrips,
    this.completedTrips = 0,
    this.delayedTrips = 0,
    this.gpsIssueVehicles = 0,
    this.pendingExpensesCount = 0,
    required this.monthlyExpenses,
    this.monthlyRevenue = 0,
    this.netProfit = 0,
    this.outstandingPayments = 0,
    this.driverAdvancesOutstanding = 0,
    required this.attentionRequired,
    this.isFromCache = false,
  });

  factory DashboardKPIs.fromJson(Map<String, dynamic> json, {bool isFromCache = false}) {
    return DashboardKPIs(
      totalVehicles: (json['total_vehicles'] as num?)?.toInt() ?? 0,
      totalActiveTrucks: (json['total_active_trucks'] as num?)?.toInt() ?? 0,
      availableVehicles: (json['available_vehicles'] as num?)?.toInt() ?? 0,
      maintenanceVehicles: (json['maintenance_vehicles'] as num?)?.toInt() ?? 0,
      totalDrivers: (json['total_drivers'] as num?)?.toInt() ?? 0,
      totalActiveDrivers: (json['total_active_drivers'] as num?)?.toInt() ?? 0,
      activeTrips: (json['active_trips'] as num?)?.toInt() ?? 0,
      completedTrips: (json['completed_trips'] as num?)?.toInt() ?? 0,
      delayedTrips: (json['delayed_trips'] as num?)?.toInt() ?? 0,
      gpsIssueVehicles: (json['gps_issue_vehicles'] as num?)?.toInt() ?? 0,
      pendingExpensesCount: (json['pending_expenses_count'] as num?)?.toInt() ?? 0,
      monthlyExpenses: (json['monthly_expenses'] as num?)?.toDouble() ?? 0.0,
      monthlyRevenue: (json['monthly_revenue'] as num?)?.toDouble() ?? 0.0,
      netProfit: (json['net_profit'] as num?)?.toDouble() ?? 0.0,
      outstandingPayments: (json['outstanding_payments'] as num?)?.toDouble() ?? 0.0,
      driverAdvancesOutstanding:
          (json['driver_advances_outstanding'] as num?)?.toDouble() ?? 0.0,
      attentionRequired: (json['attention_required'] as num?)?.toInt() ?? 0,
      isFromCache: isFromCache,
    );
  }

  Map<String, dynamic> toJson() => {
        'total_vehicles': totalVehicles,
        'total_active_trucks': totalActiveTrucks,
        'available_vehicles': availableVehicles,
        'maintenance_vehicles': maintenanceVehicles,
        'total_drivers': totalDrivers,
        'total_active_drivers': totalActiveDrivers,
        'active_trips': activeTrips,
        'completed_trips': completedTrips,
        'delayed_trips': delayedTrips,
        'gps_issue_vehicles': gpsIssueVehicles,
        'pending_expenses_count': pendingExpensesCount,
        'monthly_expenses': monthlyExpenses,
        'monthly_revenue': monthlyRevenue,
        'net_profit': netProfit,
        'outstanding_payments': outstandingPayments,
        'driver_advances_outstanding': driverAdvancesOutstanding,
        'attention_required': attentionRequired,
      };
}

class RecentActivityItem {
  final int id;
  final String title;
  final String description;
  final String type;
  final String status;
  final String? timestamp;

  const RecentActivityItem({
    required this.id,
    required this.title,
    required this.description,
    required this.type,
    required this.status,
    this.timestamp,
  });

  factory RecentActivityItem.fromJson(Map<String, dynamic> json) {
    return RecentActivityItem(
      id: (json['id'] as num?)?.toInt() ?? 0,
      title: json['title']?.toString() ?? 'Fleet Event',
      description: json['description']?.toString() ?? '',
      type: json['type']?.toString() ?? 'ticket',
      status: json['status']?.toString() ?? 'PENDING',
      timestamp: json['timestamp']?.toString(),
    );
  }
}

class DashboardRepository {
  final Dio _dio;
  final OfflineCacheService _cache;

  DashboardRepository(this._dio, this._cache);

  Future<DashboardKPIs> getKPIs() async {
    final companyId = await SecureStorage.getCompanyId();
    try {
      // Fetch authoritative backend sources in parallel; fall back gracefully per permission
      final results = await Future.wait([
        _safeGet('/api/v1/owner/dashboard/kpis'),
        _safeGet('/api/v1/dashboard/kpis'),
        _safeGet('/api/v1/analytics/overview', query: {'period': 'mtd'}),
        _safeGet('/api/v1/assets/hardware/stats'),
        _safeGet('/api/v1/owner/dashboard/trips', query: {'status': 'DELAYED', 'limit': 50}),
      ]);

      final ownerKpis = results[0] is Map ? Map<String, dynamic>.from(results[0] as Map) : {};
      final webKpis = results[1] is Map ? Map<String, dynamic>.from(results[1] as Map) : {};
      final overview = results[2] is Map ? Map<String, dynamic>.from(results[2] as Map) : {};
      final hwStats = results[3] is Map ? Map<String, dynamic>.from(results[3] as Map) : {};
      final delayedTripsList = results[4] is List ? results[4] as List : const [];

      final kpiMap = <String, dynamic>{};
      if (overview['kpis'] is List) {
        for (final item in overview['kpis'] as List) {
          if (item is Map && item['code'] != null) {
            kpiMap[item['code'].toString()] = item['value'];
          }
        }
      }

      final vehObj = webKpis['vehicles'] is Map ? webKpis['vehicles'] as Map : const {};
      final drvObj = webKpis['drivers'] is Map ? webKpis['drivers'] as Map : const {};
      final tripObj = webKpis['trips'] is Map ? webKpis['trips'] as Map : const {};

      final totalVehicles = (kpiMap['total_fleet_size'] as num?)?.toInt() ??
          (vehObj['total'] as num?)?.toInt() ??
          (ownerKpis['total_active_trucks'] as num?)?.toInt() ??
          0;
      final activeVehicles = (kpiMap['active_vehicles'] as num?)?.toInt() ??
          (vehObj['active'] as num?)?.toInt() ??
          (ownerKpis['total_active_trucks'] as num?)?.toInt() ??
          0;
      final maintVehicles = (kpiMap['vehicles_under_maintenance'] as num?)?.toInt() ??
          (vehObj['maintenance'] as num?)?.toInt() ??
          0;
      final ongoingTrips = (kpiMap['ongoing_trips'] as num?)?.toInt() ??
          (ownerKpis['active_trips'] as num?)?.toInt() ??
          (tripObj['active'] as num?)?.toInt() ??
          0;
      final availableVehicles = (activeVehicles - ongoingTrips).clamp(0, activeVehicles);

      final monthlyRev = (kpiMap['total_revenue'] as num?)?.toDouble() ??
          (ownerKpis['monthly_revenue'] as num?)?.toDouble() ??
          0.0;
      final monthlyExp = (kpiMap['total_expenditure'] as num?)?.toDouble() ??
          (ownerKpis['monthly_expenses'] as num?)?.toDouble() ??
          0.0;
      final netProfit = (kpiMap['net_operating_profit'] as num?)?.toDouble() ??
          (monthlyRev - monthlyExp);

      final merged = DashboardKPIs(
        totalVehicles: totalVehicles,
        totalActiveTrucks: activeVehicles,
        availableVehicles: availableVehicles,
        maintenanceVehicles: maintVehicles,
        totalDrivers: (drvObj['total'] as num?)?.toInt() ??
            (ownerKpis['total_active_drivers'] as num?)?.toInt() ??
            0,
        totalActiveDrivers: (ownerKpis['total_active_drivers'] as num?)?.toInt() ??
            (drvObj['active'] as num?)?.toInt() ??
            0,
        activeTrips: ongoingTrips,
        completedTrips: (kpiMap['completed_trips'] as num?)?.toInt() ??
            (tripObj['completed'] as num?)?.toInt() ??
            0,
        delayedTrips: delayedTripsList.length,
        gpsIssueVehicles: (hwStats['disconnected_devices'] as num?)?.toInt() ??
            (hwStats['vehicles_without_gps'] as num?)?.toInt() ??
            0,
        pendingExpensesCount:
            (kpiMap['pending_expense_approvals'] as num?)?.toInt() ?? 0,
        monthlyExpenses: monthlyExp,
        monthlyRevenue: monthlyRev,
        netProfit: netProfit,
        outstandingPayments:
            (kpiMap['outstanding_payments'] as num?)?.toDouble() ?? 0.0,
        attentionRequired:
            (ownerKpis['attention_required'] as num?)?.toInt() ?? 0,
      );

      await _cache.writeJson(
        'dashboard_kpis',
        merged.toJson(),
        companyId: companyId,
      );
      return merged;
    } catch (e) {
      final cached =
          await _cache.readJson('dashboard_kpis', companyId: companyId);
      if (cached != null && cached.data is Map) {
        return DashboardKPIs.fromJson(
          Map<String, dynamic>.from(cached.data as Map),
          isFromCache: true,
        );
      }
      throw ApiException.fromDio(e);
    }
  }

  Future<dynamic> _safeGet(String path, {Map<String, dynamic>? query}) async {
    try {
      final res = await _dio.get(path, queryParameters: query);
      return res.data;
    } catch (e) {
      final apiErr = ApiException.fromDio(e);
      if (apiErr.isNetworkError) rethrow;
      return null;
    }
  }

  Future<List<RecentActivityItem>> getRecentActivity() async {
    final companyId = await SecureStorage.getCompanyId();
    try {
      final response = await _dio.get(
        '/api/v1/owner/dashboard/recent-activity',
        queryParameters: {'limit': 8},
      );
      final data = response.data as List;
      await _cache.writeJson('recent_activity', data, companyId: companyId);
      return data
          .map((item) => RecentActivityItem.fromJson(Map<String, dynamic>.from(item as Map)))
          .toList();
    } catch (e) {
      final cached =
          await _cache.readJson('recent_activity', companyId: companyId);
      if (cached != null && cached.data is List) {
        return (cached.data as List)
            .whereType<Map>()
            .map((item) => RecentActivityItem.fromJson(Map<String, dynamic>.from(item)))
            .toList();
      }
      throw ApiException.fromDio(e);
    }
  }
}
