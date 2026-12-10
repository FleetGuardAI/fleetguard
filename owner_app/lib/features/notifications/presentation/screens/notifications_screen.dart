import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:intl/intl.dart';
import '../../../../core/network/api_client.dart';
import '../../../../core/storage/offline_cache_service.dart';
import '../../../../core/theme/app_colors.dart';
import '../../../../core/widgets/empty_state_widget.dart';
import '../../../../core/widgets/error_state_widget.dart';
import '../../../trip/data/trip_repository.dart';
import '../../../trip/presentation/screens/trip_detail_screen.dart';

final notificationsProvider = FutureProvider<List<dynamic>>((ref) async {
  final dio = ref.watch(apiClientProvider).dio;
  try {
    final response = await dio.get('/api/v1/notifications');
    return response.data is List ? response.data as List<dynamic> : const [];
  } on DioException catch (e) {
    if (e.response?.statusCode == 404) {
      return [];
    }
    rethrow;
  }
});

final unreadNotificationsCountProvider = FutureProvider<int>((ref) async {
  final dio = ref.watch(apiClientProvider).dio;
  try {
    final response = await dio.get('/api/v1/notifications/unread-count');
    final data = response.data;
    if (data is Map && data['unread_count'] != null) {
      return int.tryParse(data['unread_count'].toString()) ?? 0;
    }
    return 0;
  } catch (_) {
    return 0;
  }
});

class NotificationsScreen extends ConsumerStatefulWidget {
  const NotificationsScreen({super.key});

  @override
  ConsumerState<NotificationsScreen> createState() =>
      _NotificationsScreenState();
}

class _NotificationsScreenState extends ConsumerState<NotificationsScreen> {
  String _categoryFilter = 'ALL'; // ALL, UNREAD, TRIPS, EXPENSES, DOCUMENTS, MAINTENANCE

  Future<void> _markAsRead(int notificationId) async {
    final apiClient = ref.read(apiClientProvider);
    try {
      await apiClient.dio.put('/api/v1/notifications/$notificationId/read');
      ref.invalidate(notificationsProvider);
      ref.invalidate(unreadNotificationsCountProvider);
    } on DioException catch (e) {
      if (e.type == DioExceptionType.connectionError ||
          e.type == DioExceptionType.connectionTimeout) {
        final cache = ref.read(offlineCacheServiceProvider);
        await cache.enqueueSafeAction(
          PendingSyncAction(
            id: 'notif_read_$notificationId',
            type: 'MARK_NOTIFICATION_READ',
            endpoint: '/api/v1/notifications/$notificationId/read',
            method: 'PUT',
            createdAt: DateTime.now().toUtc(),
          ),
        );
        final list = await cache.getPendingActions();
        ref.read(pendingSyncCountProvider.notifier).state = list.length;
        if (mounted) {
          ScaffoldMessenger.of(context).showSnackBar(
            const SnackBar(
                content: Text('Offline: queued read acknowledgement for sync.')),
          );
        }
        return;
      }
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text(ApiException.fromDio(e).message)),
        );
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Failed to mark as read: $e')),
        );
      }
    }
  }

  Future<void> _markAllAsRead() async {
    final apiClient = ref.read(apiClientProvider);
    try {
      await apiClient.dio.put('/api/v1/notifications/read-all');
      ref.invalidate(notificationsProvider);
      ref.invalidate(unreadNotificationsCountProvider);
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text('All notifications marked read'),
            backgroundColor: AppColors.primary,
          ),
        );
      }
    } on DioException catch (e) {
      if (e.type == DioExceptionType.connectionError ||
          e.type == DioExceptionType.connectionTimeout) {
        final cache = ref.read(offlineCacheServiceProvider);
        await cache.enqueueSafeAction(
          PendingSyncAction(
            id: 'notif_read_all',
            type: 'MARK_ALL_NOTIFICATIONS_READ',
            endpoint: '/api/v1/notifications/read-all',
            method: 'PUT',
            createdAt: DateTime.now().toUtc(),
          ),
        );
        final list = await cache.getPendingActions();
        ref.read(pendingSyncCountProvider.notifier).state = list.length;
        if (mounted) {
          ScaffoldMessenger.of(context).showSnackBar(
            const SnackBar(
                content: Text('Offline: queued read-all action for sync.')),
          );
        }
        return;
      }
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text(ApiException.fromDio(e).message)),
        );
      }
    }
  }

  bool _matchesFilter(Map<String, dynamic> notif) {
    if (_categoryFilter == 'ALL') return true;
    if (_categoryFilter == 'UNREAD') return notif['is_read'] != true;
    final refType =
        (notif['reference_type'] ?? notif['category'] ?? '').toString().toUpperCase();
    final title = (notif['title'] ?? '').toString().toUpperCase();
    switch (_categoryFilter) {
      case 'TRIPS':
        return refType.contains('TRIP') || title.contains('TRIP');
      case 'EXPENSES':
        return refType.contains('EXPENSE') ||
            refType.contains('PAY') ||
            title.contains('EXPENSE');
      case 'DOCUMENTS':
        return refType.contains('DOC') ||
            title.contains('DOC') ||
            title.contains('EXPIR');
      case 'MAINTENANCE':
        return refType.contains('MAINT') ||
            refType.contains('BREAKDOWN') ||
            title.contains('MAINT') ||
            title.contains('BREAKDOWN');
      default:
        return true;
    }
  }

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final notificationsAsync = ref.watch(notificationsProvider);

    return Scaffold(
      backgroundColor:
          isDark ? AppColors.darkBackground : AppColors.lightBackground,
      appBar: AppBar(
        title: const Text('Notifications'),
        actions: [
          IconButton(
            icon: const Icon(Icons.done_all_rounded),
            onPressed: _markAllAsRead,
            tooltip: 'Mark all as read',
          ),
        ],
      ),
      body: Column(
        children: [
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
            child: Row(
              children: ['ALL', 'UNREAD', 'TRIPS', 'EXPENSES', 'DOCUMENTS', 'MAINTENANCE']
                  .map((c) => Padding(
                        padding: const EdgeInsets.only(right: 8),
                        child: ChoiceChip(
                          label: Text(c),
                          selected: _categoryFilter == c,
                          onSelected: (_) =>
                              setState(() => _categoryFilter = c),
                        ),
                      ))
                  .toList(),
            ),
          ),
          Expanded(
            child: notificationsAsync.when(
              data: (notifications) {
                final filtered = notifications
                    .whereType<Map>()
                    .map((e) => Map<String, dynamic>.from(e))
                    .where(_matchesFilter)
                    .toList();

                if (filtered.isEmpty) {
                  return const EmptyStateWidget(
                    icon: Icons.notifications_none_rounded,
                    title: 'No Notifications',
                    message:
                        'Alerts for trips, expenses, compliance and maintenance will appear here.',
                  );
                }

                return RefreshIndicator(
                  onRefresh: () async {
                    ref.invalidate(notificationsProvider);
                    ref.invalidate(unreadNotificationsCountProvider);
                  },
                  child: ListView.separated(
                    itemCount: filtered.length,
                    separatorBuilder: (_, __) => Divider(
                      color: isDark
                          ? AppColors.darkBorder
                          : AppColors.lightBorder,
                      height: 1,
                    ),
                    itemBuilder: (context, index) {
                      final notif = filtered[index];
                      final isRead = notif['is_read'] == true;
                      final rawId = notif['id'];
                      final notifId = rawId is int
                          ? rawId
                          : int.tryParse(rawId?.toString() ?? '');
                      final parsedDate = DateTime.tryParse(
                        notif['created_at']?.toString() ?? '',
                      )?.toLocal();
                      final formattedDate = parsedDate != null
                          ? DateFormat('MMM dd, hh:mm a').format(parsedDate)
                          : 'Recent';

                      return ListTile(
                        contentPadding: const EdgeInsets.symmetric(
                            horizontal: 16, vertical: 8),
                        tileColor: isRead
                            ? Colors.transparent
                            : AppColors.primary.withValues(alpha: 0.06),
                        leading: CircleAvatar(
                          backgroundColor: isRead
                              ? (isDark
                                  ? AppColors.darkCardBackground
                                  : Colors.grey.shade100)
                              : AppColors.primary.withValues(alpha: 0.14),
                          child: Icon(
                            Icons.notifications_rounded,
                            color: isRead ? Colors.grey : AppColors.primary,
                          ),
                        ),
                        title: Text(
                          (notif['title'] ?? 'Notification').toString(),
                          style: TextStyle(
                            fontWeight:
                                isRead ? FontWeight.w500 : FontWeight.w700,
                          ),
                        ),
                        subtitle: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            const SizedBox(height: 4),
                            Text(
                              (notif['description'] ?? notif['message'] ?? '')
                                  .toString(),
                            ),
                            const SizedBox(height: 4),
                            Text(
                              formattedDate,
                              style: TextStyle(
                                  fontSize: 11, color: Colors.grey.shade600),
                            ),
                          ],
                        ),
                        onTap: () => _handleNotificationTap(notif, notifId, isRead),
                      );
                    },
                  ),
                );
              },
              loading: () => const Center(child: CircularProgressIndicator()),
              error: (err, _) => ErrorStateWidget(
                message: 'Failed to load notifications: $err',
                onRetry: () => ref.invalidate(notificationsProvider),
              ),
            ),
          ),
        ],
      ),
    );
  }

  Future<void> _handleNotificationTap(
    Map<String, dynamic> notif,
    int? notifId,
    bool isRead,
  ) async {
    if (!isRead && notifId != null) {
      _markAsRead(notifId);
    }
    final refType = (notif['reference_type'] ?? '').toString().toLowerCase();
    final titleLower = (notif['title'] ?? '').toString().toLowerCase();
    final data = notif['data'];
    int? tripId;
    if (data is Map && data['trip_id'] != null) {
      tripId = int.tryParse(data['trip_id'].toString());
    }
    if (tripId != null && mounted) {
      try {
        final tripRepo = ref.read(ownerTripRepositoryProvider);
        final trip = await tripRepo.getTripDetail(tripId);
        if (mounted) {
          Navigator.push(
            context,
            MaterialPageRoute(builder: (_) => TripDetailScreen(trip: trip)),
          );
        }
      } catch (_) {
        if (mounted) context.push('/trips');
      }
    } else if ((refType == 'expense' || titleLower.contains('expense')) &&
        mounted) {
      context.push('/finance');
    } else if ((refType.contains('pay') || titleLower.contains('payout')) &&
        mounted) {
      context.push('/payments');
    } else if ((refType == 'maintenance' ||
            refType == 'breakdown' ||
            titleLower.contains('maintenance') ||
            titleLower.contains('breakdown')) &&
        mounted) {
      context.push('/maintenance');
    } else if ((refType == 'document' ||
            titleLower.contains('document') ||
            titleLower.contains('expir')) &&
        mounted) {
      context.push('/documents');
    } else if ((titleLower.contains('sos') || titleLower.contains('emergency')) &&
        mounted) {
      context.push('/operations');
    } else if ((titleLower.contains('gps') || titleLower.contains('deviation')) &&
        mounted) {
      context.push('/tracking');
    }
  }
}
