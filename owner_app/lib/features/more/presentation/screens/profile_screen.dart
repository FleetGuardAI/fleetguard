import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:intl/intl.dart';
import 'package:qr_flutter/qr_flutter.dart';
import '../../../../core/network/api_client.dart';
import '../../../../core/services/auth_service.dart';
import '../../../../core/services/owner_realtime_service.dart';
import '../../../../core/storage/offline_cache_service.dart';
import '../../../../core/theme/app_colors.dart';
import '../../../../core/widgets/vahan_components.dart';
import '../../../notifications/presentation/screens/notifications_screen.dart';

class ProfileScreen extends ConsumerStatefulWidget {
  const ProfileScreen({super.key});

  @override
  ConsumerState<ProfileScreen> createState() => _ProfileScreenState();
}

class _ProfileScreenState extends ConsumerState<ProfileScreen> {
  Future<void> _showCompanyEditor(UserProfile profile) async {
    final companyCtrl = TextEditingController(text: profile.companyName ?? '');
    final ownerCtrl = TextEditingController(text: profile.fullName);
    final emailCtrl = TextEditingController(text: profile.email ?? '');
    final phoneCtrl = TextEditingController(text: profile.phone ?? '');
    bool saving = false;

    await showDialog(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDialogState) => AlertDialog(
          title: const Text('Edit Company Profile'),
          content: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                TextField(
                  controller: companyCtrl,
                  decoration: const InputDecoration(
                    labelText: 'Company Name *',
                    border: OutlineInputBorder(),
                  ),
                ),
                const SizedBox(height: 10),
                TextField(
                  controller: ownerCtrl,
                  decoration: const InputDecoration(
                    labelText: 'Owner Name',
                    border: OutlineInputBorder(),
                  ),
                ),
                const SizedBox(height: 10),
                TextField(
                  controller: emailCtrl,
                  keyboardType: TextInputType.emailAddress,
                  decoration: const InputDecoration(
                    labelText: 'Corporate Email',
                    border: OutlineInputBorder(),
                  ),
                ),
                const SizedBox(height: 10),
                TextField(
                  controller: phoneCtrl,
                  keyboardType: TextInputType.phone,
                  decoration: const InputDecoration(
                    labelText: 'Primary Mobile Number',
                    border: OutlineInputBorder(),
                  ),
                ),
              ],
            ),
          ),
          actions: [
            TextButton(
              onPressed: saving ? null : () => Navigator.pop(ctx),
              child: const Text('Cancel'),
            ),
            ElevatedButton(
              onPressed: saving
                  ? null
                  : () async {
                      if (companyCtrl.text.trim().length < 2) {
                        ScaffoldMessenger.of(ctx).showSnackBar(
                          const SnackBar(
                              content: Text('Company name is required.')),
                        );
                        return;
                      }
                      setDialogState(() => saving = true);
                      try {
                        await ref
                            .read(apiClientProvider)
                            .dio
                            .patch('/api/v1/auth/company', data: {
                          'company_name': companyCtrl.text.trim(),
                          if (ownerCtrl.text.trim().isNotEmpty)
                            'owner_name': ownerCtrl.text.trim(),
                          if (emailCtrl.text.trim().isNotEmpty)
                            'email': emailCtrl.text.trim(),
                          if (phoneCtrl.text.trim().isNotEmpty)
                            'mobile_number': phoneCtrl.text.trim(),
                        });
                        ref.invalidate(userProfileProvider);
                        if (ctx.mounted) Navigator.pop(ctx);
                        if (mounted) {
                          ScaffoldMessenger.of(context).showSnackBar(
                            const SnackBar(
                              content: Text('Company profile updated.'),
                              backgroundColor: AppColors.primary,
                            ),
                          );
                        }
                      } catch (e) {
                        setDialogState(() => saving = false);
                        if (ctx.mounted) {
                          ScaffoldMessenger.of(ctx).showSnackBar(
                            SnackBar(
                              content: Text(ApiException.fromDio(e).message),
                              backgroundColor: Colors.red,
                            ),
                          );
                        }
                      }
                    },
              child: saving
                  ? const SizedBox(
                      width: 16,
                      height: 16,
                      child: CircularProgressIndicator(strokeWidth: 2),
                    )
                  : const Text('Save'),
            ),
          ],
        ),
      ),
    );
  }

  Future<void> _showOwnerQrModal() async {
    try {
      final res = await ref
          .read(apiClientProvider)
          .dio
          .post('/api/v1/auth/owner-qr/generate');
      final data = res.data is Map
          ? Map<String, dynamic>.from(res.data as Map)
          : <String, dynamic>{};
      final token = (data['qr_token'] ?? data['token'] ?? '').toString();
      if (!mounted) return;
      if (token.isEmpty) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('QR token missing in response.')),
        );
        return;
      }
      await showDialog(
        context: context,
        builder: (ctx) => AlertDialog(
          title: const Text('Owner Companion Pairing QR'),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              QrImageView(
                data: token,
                version: QrVersions.auto,
                size: 200,
                backgroundColor: Colors.white,
              ),
              const SizedBox(height: 12),
              const Text(
                'Scan this short-lived QR code from another authorized Owner App device to pair securely.',
                textAlign: TextAlign.center,
                style: TextStyle(fontSize: 12, color: Colors.grey),
              ),
            ],
          ),
          actions: [
            TextButton.icon(
              onPressed: () {
                Clipboard.setData(ClipboardData(text: token));
                ScaffoldMessenger.of(ctx).showSnackBar(
                  const SnackBar(content: Text('Pairing token copied')),
                );
              },
              icon: const Icon(Icons.copy),
              label: const Text('Copy Token'),
            ),
            ElevatedButton(
              onPressed: () => Navigator.pop(ctx),
              child: const Text('Close'),
            ),
          ],
        ),
      );
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(ApiException.fromDio(e).message),
            backgroundColor: Colors.red,
          ),
        );
      }
    }
  }

  Future<void> _showActiveSessionsModal() async {
    try {
      final res =
          await ref.read(apiClientProvider).dio.get('/api/v1/auth/sessions');
      final list = res.data is Map && res.data['sessions'] is List
          ? (res.data['sessions'] as List)
              .whereType<Map>()
              .map((e) => Map<String, dynamic>.from(e))
              .toList()
          : <Map<String, dynamic>>[];

      if (!mounted) return;
      await showModalBottomSheet(
        context: context,
        isScrollControlled: true,
        builder: (ctx) => StatefulBuilder(
          builder: (ctx, setSheetState) => Padding(
            padding: const EdgeInsets.all(16),
            child: SizedBox(
              height: MediaQuery.of(ctx).size.height * 0.6,
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Text(
                    'Active Login Sessions',
                    style: TextStyle(fontWeight: FontWeight.bold, fontSize: 18),
                  ),
                  const SizedBox(height: 8),
                  Expanded(
                    child: list.isEmpty
                        ? const Center(child: Text('No active sessions found.'))
                        : ListView.builder(
                            itemCount: list.length,
                            itemBuilder: (_, idx) {
                              final s = list[idx];
                              final created = DateTime.tryParse(
                                  s['created_at']?.toString() ?? '');
                              final seen = DateTime.tryParse(
                                  s['last_seen_at']?.toString() ?? '');
                              return ListTile(
                                leading: const Icon(Icons.devices_rounded),
                                title: Text('Session #${s['id']}'),
                                subtitle: Text(
                                  'Created: ${created != null ? DateFormat('MMM d, HH:mm').format(created.toLocal()) : '-'}\nLast active: ${seen != null ? DateFormat('MMM d, HH:mm').format(seen.toLocal()) : '-'}',
                                ),
                                trailing: IconButton(
                                  icon: const Icon(Icons.logout_rounded,
                                      color: AppColors.statusRed),
                                  tooltip: 'Revoke Session',
                                  onPressed: () async {
                                    try {
                                      await ref
                                          .read(apiClientProvider)
                                          .dio
                                          .delete(
                                              '/api/v1/auth/sessions/${s['id']}');
                                      setSheetState(() {
                                        list.removeAt(idx);
                                      });
                                    } catch (e) {
                                      if (ctx.mounted) {
                                        ScaffoldMessenger.of(ctx).showSnackBar(
                                          SnackBar(
                                              content: Text(
                                                  ApiException.fromDio(e)
                                                      .message)),
                                        );
                                      }
                                    }
                                  },
                                ),
                              );
                            },
                          ),
                  ),
                ],
              ),
            ),
          ),
        ),
      );
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text(ApiException.fromDio(e).message)),
        );
      }
    }
  }

  Future<void> _showPendingSyncModal() async {
    final cache = ref.read(offlineCacheServiceProvider);
    var items = await cache.getPendingActions();
    if (!mounted) return;
    await showModalBottomSheet(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setSheetState) => Padding(
          padding: const EdgeInsets.all(16),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  Text('Pending Offline Actions (${items.length})',
                      style: const TextStyle(
                          fontWeight: FontWeight.bold, fontSize: 16)),
                  if (items.isNotEmpty)
                    ElevatedButton.icon(
                      onPressed: () async {
                        await ref
                            .read(apiClientProvider)
                            .flushPendingActions();
                        items = await cache.getPendingActions();
                        ref.read(pendingSyncCountProvider.notifier).state =
                            items.length;
                        if (ctx.mounted) setSheetState(() {});
                      },
                      icon: const Icon(Icons.sync_rounded, size: 16),
                      label: const Text('Sync Now'),
                    ),
                ],
              ),
              const SizedBox(height: 12),
              if (items.isEmpty)
                const Padding(
                  padding: EdgeInsets.symmetric(vertical: 20),
                  child: Center(child: Text('All queued actions are synced.')),
                )
              else
                ConstrainedBox(
                  constraints: const BoxConstraints(maxHeight: 260),
                  child: ListView.builder(
                    shrinkWrap: true,
                    itemCount: items.length,
                    itemBuilder: (_, idx) {
                      final a = items[idx];
                      return ListTile(
                        dense: true,
                        leading: const Icon(Icons.pending_actions_rounded),
                        title: Text(a.type),
                        subtitle: Text('${a.method} ${a.endpoint}'),
                      );
                    },
                  ),
                ),
            ],
          ),
        ),
      ),
    );
  }

  Future<void> _handleLogout() async {
    final ok = await showVahanConfirmDialog(
      context,
      title: 'Sign Out',
      message:
          'Sign out of THE VAHAN Owner App and clear cached company data from this device?',
      confirmLabel: 'Logout',
      confirmColor: AppColors.statusRed,
    );
    if (!ok) return;
    ref.read(ownerRealtimeServiceProvider).stop();
    await ref.read(authServiceProvider).logout();
    if (mounted) {
      context.go('/login');
    }
  }

  @override
  Widget build(BuildContext context) {
    final profileAsync = ref.watch(userProfileProvider);
    final unread = ref.watch(unreadNotificationsCountProvider).valueOrNull ?? 0;
    final pendingSync = ref.watch(pendingSyncCountProvider);
    final profile = profileAsync.valueOrNull;

    final canManageTeam = profile == null ||
        profile.hasAnyPermission(['users.view', 'users.manage', 'roles.view']);
    final canEditCompany = profile == null ||
        profile.hasPermission('company_settings.update');

    return Scaffold(
      appBar: AppBar(
        title: const Text('Account & Governance'),
        actions: [
          IconButton(
            icon: const Icon(Icons.refresh_rounded),
            onPressed: () => ref.invalidate(userProfileProvider),
          ),
        ],
      ),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          VahanCard(
            padding: const EdgeInsets.all(16),
            child: Row(
              children: [
                CircleAvatar(
                  radius: 28,
                  backgroundColor: AppColors.primary.withValues(alpha: 0.14),
                  child: Text(
                    (profile?.fullName.isNotEmpty ?? false)
                        ? profile!.fullName[0].toUpperCase()
                        : 'V',
                    style: const TextStyle(
                      fontSize: 22,
                      fontWeight: FontWeight.bold,
                      color: AppColors.primary,
                    ),
                  ),
                ),
                const SizedBox(width: 14),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        profile?.fullName ?? 'Fleet Administrator',
                        style: const TextStyle(
                            fontWeight: FontWeight.bold, fontSize: 17),
                      ),
                      const SizedBox(height: 2),
                      Text(
                        '${profile?.roleName ?? profile?.role ?? 'OWNER'} • ${profile?.companyName ?? 'THE VAHAN Workspace'}',
                        style: const TextStyle(
                          fontSize: 13,
                          color: AppColors.primary,
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                      if (profile?.email != null || profile?.phone != null)
                        Text(
                          profile?.email ?? profile?.phone ?? '',
                          style:
                              const TextStyle(fontSize: 12, color: Colors.grey),
                        ),
                    ],
                  ),
                ),
                if (canEditCompany && profile != null)
                  IconButton(
                    icon: const Icon(Icons.edit_outlined),
                    tooltip: 'Edit Company Profile',
                    onPressed: () => _showCompanyEditor(profile),
                  ),
              ],
            ),
          ),
          const SizedBox(height: 20),
          const Text(
            'COMPANY & SECURITY',
            style: TextStyle(
                fontSize: 12,
                fontWeight: FontWeight.w700,
                letterSpacing: 1.0,
                color: Colors.grey),
          ),
          const SizedBox(height: 8),
          if (canManageTeam)
            _tile(
              icon: Icons.admin_panel_settings_outlined,
              title: 'Team Users, Roles & Permissions',
              subtitle: 'Invite dashboard staff, assign roles & revoke sessions',
              onTap: () => context.push('/team'),
            ),
          if (profile == null || profile.isOwnerOrAdmin)
            _tile(
              icon: Icons.qr_code_2_rounded,
              title: 'Owner Companion QR Pairing',
              subtitle: 'Generate short-lived login QR for trusted devices',
              onTap: _showOwnerQrModal,
            ),
          _tile(
            icon: Icons.devices_other_rounded,
            title: 'Active Sessions',
            subtitle: 'Review and revoke signed-in web/mobile sessions',
            onTap: _showActiveSessionsModal,
          ),
          const SizedBox(height: 16),
          const Text(
            'WORKSPACE & TOOLS',
            style: TextStyle(
                fontSize: 12,
                fontWeight: FontWeight.w700,
                letterSpacing: 1.0,
                color: Colors.grey),
          ),
          const SizedBox(height: 8),
          _tile(
            icon: Icons.notifications_active_outlined,
            title: 'Notifications',
            subtitle: unread > 0 ? '$unread unread alerts' : 'All caught up',
            onTap: () => context.push('/notifications'),
          ),
          _tile(
            icon: Icons.smart_toy_outlined,
            title: 'THE VAHAN AI Copilot',
            subtitle: 'Ask questions across trips, costs & compliance',
            onTap: () => context.push('/copilot'),
          ),
          _tile(
            icon: Icons.support_agent_rounded,
            title: 'Help & Support Tickets',
            subtitle: 'Open or follow up on operational support requests',
            onTap: () => context.push('/support'),
          ),
          _tile(
            icon: Icons.sync_rounded,
            title: 'Offline Sync Queue & Cache',
            subtitle: pendingSync > 0
                ? '$pendingSync queued safe action(s) waiting to sync'
                : 'Up to date • Cached snapshots healthy',
            onTap: _showPendingSyncModal,
          ),
          _tile(
            icon: Icons.tune_rounded,
            title: 'App Settings',
            subtitle: 'Theme, language (EN/HI) & storage management',
            onTap: () => context.push('/settings'),
          ),
          const SizedBox(height: 20),
          SizedBox(
            width: double.infinity,
            child: OutlinedButton.icon(
              style: OutlinedButton.styleFrom(
                foregroundColor: AppColors.statusRed,
                side: const BorderSide(color: AppColors.statusRed),
                padding: const EdgeInsets.symmetric(vertical: 14),
              ),
              onPressed: _handleLogout,
              icon: const Icon(Icons.logout_rounded),
              label: const Text('Logout of THE VAHAN Owner'),
            ),
          ),
          const SizedBox(height: 24),
        ],
      ),
    );
  }

  Widget _tile({
    required IconData icon,
    required String title,
    required String subtitle,
    required VoidCallback onTap,
  }) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 8),
      child: VahanCard(
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
        onTap: onTap,
        child: Row(
          children: [
            Container(
              padding: const EdgeInsets.all(10),
              decoration: BoxDecoration(
                color: AppColors.primary.withValues(alpha: 0.1),
                borderRadius: BorderRadius.circular(10),
              ),
              child: Icon(icon, color: AppColors.primary, size: 20),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(title,
                      style: const TextStyle(
                          fontWeight: FontWeight.w700, fontSize: 14)),
                  const SizedBox(height: 2),
                  Text(subtitle,
                      style: const TextStyle(fontSize: 12, color: Colors.grey)),
                ],
              ),
            ),
            const Icon(Icons.chevron_right_rounded, color: Colors.grey),
          ],
        ),
      ),
    );
  }
}
