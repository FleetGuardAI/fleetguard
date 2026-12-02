import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../../core/config/theme/app_colors.dart';
import '../../../../core/widgets/vahan_widgets.dart';
import '../../data/notification_repository.dart';

class NotificationScreen extends ConsumerWidget {
  const NotificationScreen({super.key});

  void _navigateForNotification(BuildContext context, Map<dynamic, dynamic> notif) {
    final category = (notif['category'] ?? notif['type'] ?? '').toString().toUpperCase();
    final refId = notif['reference_id'] ?? notif['entity_id'];

    if (category.contains('TRIP') || category.contains('ROUTE')) {
      if (refId != null) {
        context.push('/trip/$refId');
      } else {
        context.go('/trips');
      }
    } else if (category.contains('EXPENSE')) {
      context.go('/expenses');
    } else if (category.contains('WALLET') || category.contains('PAYMENT') || category.contains('ADVANCE')) {
      context.go('/wallet');
    } else if (category.contains('DOCUMENT')) {
      context.push('/documents');
    } else if (category.contains('MAINTENANCE') || category.contains('VEHICLE')) {
      context.push('/vehicle');
    } else if (category.contains('TICKET') || category.contains('ASSISTANCE') || category.contains('SUPPORT')) {
      context.push('/support');
    } else if (category.contains('SOS') || category.contains('EMERGENCY')) {
      context.push('/emergency');
    }
  }

  String _formatDate(String? dateStr) {
    if (dateStr == null || dateStr.isEmpty) return 'Just now';
    final parsed = DateTime.tryParse(dateStr)?.toLocal();
    if (parsed == null) return dateStr;
    return '${parsed.day}/${parsed.month}/${parsed.year} ${parsed.hour}:${parsed.minute.toString().padLeft(2, '0')}';
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final notificationsAsync = ref.watch(notificationsProvider);

    return Scaffold(
      appBar: VahanAppHeader(
        title: 'Notifications',
        showBack: true,
        actions: [
          IconButton(
            icon: const Icon(Icons.done_all_rounded),
            tooltip: 'Mark all as read',
            onPressed: () async {
              try {
                await ref.read(notificationRepositoryProvider).markAllAsRead();
                ref.invalidate(notificationsProvider);
                ref.invalidate(unreadNotificationsCountProvider);
              } catch (e) {
                if (context.mounted) {
                  ScaffoldMessenger.of(context).showSnackBar(
                    SnackBar(content: Text('Failed to mark all read: $e'), backgroundColor: AppColors.error),
                  );
                }
              }
            },
          ),
        ],
      ),
      body: notificationsAsync.when(
        loading: () => const LoadingState(message: 'Loading notifications...'),
        error: (error, _) => ErrorState(
          message: error.toString(),
          onRetry: () => ref.invalidate(notificationsProvider),
        ),
        data: (notifications) {
          if (notifications.isEmpty) {
            return const EmptyState(
              icon: Icons.notifications_none_rounded,
              title: 'You Are All Caught Up',
              subtitle: 'Trip updates, expense approvals, and document expiry reminders appear here.',
            );
          }

          return RefreshIndicator(
            onRefresh: () async {
              ref.invalidate(notificationsProvider);
              ref.invalidate(unreadNotificationsCountProvider);
            },
            child: ListView.builder(
              padding: const EdgeInsets.all(16),
              itemCount: notifications.length,
              itemBuilder: (context, index) {
                final notif = notifications[index] as Map;
                final isRead = notif['is_read'] == true;
                final int? id = notif['id'] is int ? notif['id'] as int : int.tryParse(notif['id'].toString());

                return NotificationTile(
                  title: notif['title']?.toString() ?? 'Fleet Notification',
                  body: (notif['description'] ?? notif['message'] ?? '').toString(),
                  timestampLabel: _formatDate(notif['created_at']?.toString()),
                  isRead: isRead,
                  category: (notif['category'] ?? 'GENERAL').toString(),
                  onTap: () async {
                    if (!isRead && id != null) {
                      try {
                        await ref.read(notificationRepositoryProvider).markAsRead(id);
                        ref.invalidate(notificationsProvider);
                        ref.invalidate(unreadNotificationsCountProvider);
                      } catch (e) {
                        if (context.mounted) {
                          ScaffoldMessenger.of(context).showSnackBar(
                            SnackBar(content: Text('Could not update read state: $e'), backgroundColor: AppColors.error),
                          );
                        }
                      }
                    }
                    if (context.mounted) {
                      _navigateForNotification(context, notif);
                    }
                  },
                );
              },
            ),
          );
        },
      ),
    );
  }
}
