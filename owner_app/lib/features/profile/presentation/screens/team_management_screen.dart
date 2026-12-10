import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:qr_flutter/qr_flutter.dart';
import '../../../../core/network/api_client.dart';
import '../../../../core/services/auth_service.dart';
import '../../../../core/theme/app_colors.dart';
import '../../../../core/widgets/empty_state_widget.dart';
import '../../../../core/widgets/error_state_widget.dart';
import '../../../../core/widgets/vahan_components.dart';

class TeamManagementScreen extends ConsumerStatefulWidget {
  const TeamManagementScreen({super.key});

  @override
  ConsumerState<TeamManagementScreen> createState() =>
      _TeamManagementScreenState();
}

class _TeamManagementScreenState extends ConsumerState<TeamManagementScreen>
    with SingleTickerProviderStateMixin {
  late TabController _tabController;
  bool _loading = true;
  String? _error;

  Map<String, dynamic> _summary = {};
  List<Map<String, dynamic>> _users = [];
  List<Map<String, dynamic>> _invitations = [];
  List<Map<String, dynamic>> _roles = [];
  List<Map<String, dynamic>> _departments = [];

  @override
  void initState() {
    super.initState();
    _tabController = TabController(length: 3, vsync: this);
    _load();
  }

  @override
  void dispose() {
    _tabController.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    final dio = ref.read(apiClientProvider).dio;
    try {
      final results = await Future.wait([
        dio.get('/api/v1/iam/summary').catchError((_) => null as dynamic),
        dio.get('/api/v1/iam/users'),
        dio.get('/api/v1/iam/invitations'),
        dio.get('/api/v1/iam/roles'),
        dio.get('/api/v1/iam/departments'),
      ]);

      List<Map<String, dynamic>> asList(dynamic data, [String? key]) {
        if (data is List) {
          return data
              .whereType<Map>()
              .map((e) => Map<String, dynamic>.from(e))
              .toList();
        }
        if (data is Map && key != null && data[key] is List) {
          return (data[key] as List)
              .whereType<Map>()
              .map((e) => Map<String, dynamic>.from(e))
              .toList();
        }
        if (data is Map && data['items'] is List) {
          return (data['items'] as List)
              .whereType<Map>()
              .map((e) => Map<String, dynamic>.from(e))
              .toList();
        }
        return [];
      }

      if (!mounted) return;
      setState(() {
        _summary = results[0].data is Map
            ? Map<String, dynamic>.from(results[0].data as Map)
            : {};
        _users = asList(results[1].data, 'users');
        _invitations = asList(results[2].data, 'invitations');
        _roles = asList(results[3].data, 'roles');
        _departments = asList(results[4].data, 'departments');
        _loading = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _error = ApiException.fromDio(e).message;
        _loading = false;
      });
    }
  }

  Future<void> _showInviteDialog() async {
    final nameCtrl = TextEditingController();
    final emailCtrl = TextEditingController();
    final phoneCtrl = TextEditingController();
    int? selectedRoleId =
        _roles.isNotEmpty ? (_roles.first['id'] as num?)?.toInt() : null;
    int? selectedDeptId = _departments.isNotEmpty
        ? (_departments.first['id'] as num?)?.toInt()
        : null;
    final platforms = <String>{'OWNER_WEB', 'OWNER_APP'};
    bool generateQr = true;
    bool submitting = false;

    await showDialog(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDialogState) => AlertDialog(
          title: const Text('Invite Dashboard Team Member'),
          content: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                TextField(
                  controller: nameCtrl,
                  decoration: const InputDecoration(
                    labelText: 'Full Name *',
                    border: OutlineInputBorder(),
                  ),
                ),
                const SizedBox(height: 10),
                TextField(
                  controller: emailCtrl,
                  keyboardType: TextInputType.emailAddress,
                  decoration: const InputDecoration(
                    labelText: 'Corporate Email *',
                    border: OutlineInputBorder(),
                  ),
                ),
                const SizedBox(height: 10),
                TextField(
                  controller: phoneCtrl,
                  keyboardType: TextInputType.phone,
                  decoration: const InputDecoration(
                    labelText: 'Phone Number *',
                    border: OutlineInputBorder(),
                  ),
                ),
                const SizedBox(height: 10),
                if (_roles.isNotEmpty)
                  DropdownButtonFormField<int>(
                    initialValue: selectedRoleId,
                    decoration: const InputDecoration(
                      labelText: 'Assigned Role *',
                      border: OutlineInputBorder(),
                    ),
                    items: _roles
                        .map((r) => DropdownMenuItem<int>(
                              value: (r['id'] as num).toInt(),
                              child: Text((r['name'] ?? 'Role').toString()),
                            ))
                        .toList(),
                    onChanged: (v) => setDialogState(() => selectedRoleId = v),
                  ),
                const SizedBox(height: 10),
                if (_departments.isNotEmpty)
                  DropdownButtonFormField<int>(
                    initialValue: selectedDeptId,
                    decoration: const InputDecoration(
                      labelText: 'Department',
                      border: OutlineInputBorder(),
                    ),
                    items: _departments
                        .map((d) => DropdownMenuItem<int>(
                              value: (d['id'] as num).toInt(),
                              child: Text((d['name'] ?? 'Dept').toString()),
                            ))
                        .toList(),
                    onChanged: (v) => setDialogState(() => selectedDeptId = v),
                  ),
                const SizedBox(height: 10),
                Wrap(
                  spacing: 8,
                  children: ['OWNER_WEB', 'OWNER_APP']
                      .map((p) => FilterChip(
                            label: Text(p),
                            selected: platforms.contains(p),
                            onSelected: (sel) {
                              setDialogState(() {
                                if (sel) {
                                  platforms.add(p);
                                } else if (platforms.length > 1) {
                                  platforms.remove(p);
                                }
                              });
                            },
                          ))
                      .toList(),
                ),
                SwitchListTile(
                  contentPadding: EdgeInsets.zero,
                  title: const Text('Generate Onboarding QR Code',
                      style: TextStyle(fontSize: 13)),
                  value: generateQr,
                  onChanged: (v) => setDialogState(() => generateQr = v),
                ),
              ],
            ),
          ),
          actions: [
            TextButton(
              onPressed: submitting ? null : () => Navigator.pop(ctx),
              child: const Text('Cancel'),
            ),
            ElevatedButton(
              onPressed: submitting
                  ? null
                  : () async {
                      if (nameCtrl.text.trim().length < 2 ||
                          emailCtrl.text.trim().isEmpty ||
                          phoneCtrl.text.trim().length < 8 ||
                          selectedRoleId == null) {
                        ScaffoldMessenger.of(ctx).showSnackBar(
                          const SnackBar(
                              content: Text('Complete all required fields.')),
                        );
                        return;
                      }
                      setDialogState(() => submitting = true);
                      try {
                        final res = await ref
                            .read(apiClientProvider)
                            .dio
                            .post('/api/v1/iam/invitations', data: {
                          'full_name': nameCtrl.text.trim(),
                          'email': emailCtrl.text.trim(),
                          'phone_number': phoneCtrl.text.trim(),
                          'role_id': selectedRoleId,
                          if (selectedDeptId != null)
                            'department_id': selectedDeptId,
                          'allowed_platforms': platforms.toList(),
                          'generate_qr': generateQr,
                        });
                        if (ctx.mounted) Navigator.pop(ctx);
                        await _load();
                        final data = res.data is Map
                            ? Map<String, dynamic>.from(res.data as Map)
                            : <String, dynamic>{};
                        final qrPayload = (data['qr_token'] ??
                                data['invite_url'] ??
                                data['qr_payload'] ??
                                '')
                            .toString();
                        if (mounted && qrPayload.isNotEmpty) {
                          _showQrModal(nameCtrl.text.trim(), qrPayload);
                        } else if (mounted) {
                          ScaffoldMessenger.of(context).showSnackBar(
                            const SnackBar(
                              content: Text('Staff invitation created.'),
                              backgroundColor: AppColors.primary,
                            ),
                          );
                        }
                      } catch (e) {
                        setDialogState(() => submitting = false);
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
              child: submitting
                  ? const SizedBox(
                      width: 16,
                      height: 16,
                      child: CircularProgressIndicator(strokeWidth: 2),
                    )
                  : const Text('Send Invite'),
            ),
          ],
        ),
      ),
    );
  }

  void _showQrModal(String staffName, String qrPayload) {
    showDialog(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text('Onboarding QR • $staffName'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            QrImageView(
              data: qrPayload,
              version: QrVersions.auto,
              size: 200,
              backgroundColor: Colors.white,
            ),
            const SizedBox(height: 12),
            const Text(
              'Single-use staff invitation QR. Scan in THE VAHAN Owner App or copy link.',
              textAlign: TextAlign.center,
              style: TextStyle(fontSize: 12, color: Colors.grey),
            ),
          ],
        ),
        actions: [
          TextButton.icon(
            onPressed: () {
              Clipboard.setData(ClipboardData(text: qrPayload));
              ScaffoldMessenger.of(ctx).showSnackBar(
                const SnackBar(content: Text('Invite token copied')),
              );
            },
            icon: const Icon(Icons.copy),
            label: const Text('Copy Token'),
          ),
          ElevatedButton(
            onPressed: () => Navigator.pop(ctx),
            child: const Text('Done'),
          ),
        ],
      ),
    );
  }

  Future<void> _changeUserStatus(Map<String, dynamic> user, String newStatus) async {
    String? reason;
    if (newStatus == 'SUSPENDED') {
      reason = await showVahanReasonDialog(
        context,
        title: 'Suspend ${user['full_name'] ?? 'User'}',
        label: 'Suspension Reason',
        confirmLabel: 'Suspend',
      );
      if (reason == null) return;
    }
    try {
      await ref
          .read(apiClientProvider)
          .dio
          .post('/api/v1/iam/users/${user['id']}/status', data: {
        'account_status': newStatus,
        if (reason != null) 'reason': reason,
      });
      await _load();
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text('User status set to $newStatus'),
            backgroundColor: AppColors.primary,
          ),
        );
      }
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

  Future<void> _revokeSessions(Map<String, dynamic> user) async {
    final ok = await showVahanConfirmDialog(
      context,
      title: 'Revoke Sessions',
      message:
          'Sign out ${user['full_name'] ?? 'this user'} from all web and mobile sessions?',
      confirmLabel: 'Revoke',
      confirmColor: AppColors.statusRed,
    );
    if (!ok) return;
    try {
      await ref
          .read(apiClientProvider)
          .dio
          .post('/api/v1/iam/users/${user['id']}/revoke-sessions');
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Active sessions revoked.')),
        );
      }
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

  @override
  Widget build(BuildContext context) {
    final meAsync = ref.watch(userProfileProvider);
    final profile = meAsync.valueOrNull;
    final canManageUsers = profile == null ||
        profile.hasAnyPermission(['users.view', 'users.manage', 'roles.view']);

    return Scaffold(
      appBar: AppBar(
        title: const Text('Team, Roles & Access'),
        actions: [
          IconButton(icon: const Icon(Icons.refresh), onPressed: _load),
        ],
        bottom: TabBar(
          controller: _tabController,
          tabs: [
            Tab(text: 'Users (${_users.length})'),
            Tab(text: 'Invites (${_invitations.length})'),
            Tab(text: 'Roles (${_roles.length})'),
          ],
        ),
      ),
      body: !canManageUsers
          ? const EmptyStateWidget(
              icon: Icons.lock_outline_rounded,
              title: 'Access Restricted',
              message:
                  'Your assigned role does not include team or RBAC management permissions.',
            )
          : _loading
              ? const Center(child: CircularProgressIndicator())
              : _error != null
                  ? ErrorStateWidget(message: _error!, onRetry: _load)
                  : Column(
                      children: [
                        if (_summary.isNotEmpty)
                          Padding(
                            padding: const EdgeInsets.fromLTRB(16, 12, 16, 4),
                            child: Wrap(
                              spacing: 8,
                              runSpacing: 8,
                              children: [
                                _pill('Active Users',
                                    '${_summary['active_users'] ?? _users.length}'),
                                _pill('Pending Invites',
                                    '${_summary['pending_invitations'] ?? _invitations.length}'),
                                _pill('Custom Roles',
                                    '${_summary['custom_roles'] ?? 0}'),
                              ],
                            ),
                          ),
                        Expanded(
                          child: TabBarView(
                            controller: _tabController,
                            children: [
                              _buildUsersTab(),
                              _buildInvitesTab(),
                              _buildRolesTab(),
                            ],
                          ),
                        ),
                      ],
                    ),
      floatingActionButton: canManageUsers
          ? FloatingActionButton.extended(
              onPressed: _showInviteDialog,
              backgroundColor: AppColors.primary,
              foregroundColor: Colors.white,
              icon: const Icon(Icons.person_add_alt_1_rounded),
              label: const Text('Invite Staff'),
            )
          : null,
    );
  }

  Widget _pill(String label, String val) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
      decoration: BoxDecoration(
        color: AppColors.primary.withValues(alpha: 0.1),
        borderRadius: BorderRadius.circular(10),
      ),
      child: Text('$label: $val',
          style: const TextStyle(
              fontSize: 12,
              fontWeight: FontWeight.w700,
              color: AppColors.primary)),
    );
  }

  Widget _buildUsersTab() {
    if (_users.isEmpty) {
      return const EmptyStateWidget(
        icon: Icons.group_outlined,
        title: 'No Dashboard Users',
        message: 'Invite managers, dispatchers or accountants to collaborate.',
      );
    }
    return RefreshIndicator(
      onRefresh: _load,
      child: ListView.builder(
        padding: const EdgeInsets.fromLTRB(16, 12, 16, 88),
        itemCount: _users.length,
        itemBuilder: (ctx, idx) {
          final u = _users[idx];
          final status =
              (u['account_status'] ?? (u['is_active'] == true ? 'ACTIVE' : 'INACTIVE'))
                  .toString()
                  .toUpperCase();
          final platforms = u['allowed_platforms'] is List
              ? (u['allowed_platforms'] as List).join(', ')
              : 'OWNER_WEB';
          return Padding(
            padding: const EdgeInsets.only(bottom: 10),
            child: VahanCard(
              padding: const EdgeInsets.all(14),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Expanded(
                        child: Text(
                          (u['full_name'] ?? 'User').toString(),
                          style: const TextStyle(
                              fontWeight: FontWeight.bold, fontSize: 15),
                        ),
                      ),
                      VahanStatusBadge.semantic(status),
                    ],
                  ),
                  const SizedBox(height: 4),
                  Text(
                    '${u['role_name'] ?? u['role'] ?? 'STAFF'} • ${u['department_name'] ?? 'General'}',
                    style: const TextStyle(
                        fontSize: 12,
                        color: AppColors.primary,
                        fontWeight: FontWeight.w600),
                  ),
                  const SizedBox(height: 2),
                  Text(
                    '${u['email'] ?? u['mobile_number'] ?? '-'} • Access: $platforms',
                    style: const TextStyle(fontSize: 12, color: Colors.grey),
                  ),
                  const SizedBox(height: 10),
                  Row(
                    mainAxisAlignment: MainAxisAlignment.end,
                    children: [
                      TextButton(
                        onPressed: () => _revokeSessions(u),
                        child: const Text('Revoke Sessions'),
                      ),
                      const SizedBox(width: 8),
                      if (status != 'SUSPENDED')
                        OutlinedButton(
                          onPressed: () => _changeUserStatus(u, 'SUSPENDED'),
                          child: const Text('Suspend'),
                        )
                      else
                        ElevatedButton(
                          onPressed: () => _changeUserStatus(u, 'ACTIVE'),
                          child: const Text('Reactivate'),
                        ),
                    ],
                  ),
                ],
              ),
            ),
          );
        },
      ),
    );
  }

  Widget _buildInvitesTab() {
    if (_invitations.isEmpty) {
      return EmptyStateWidget(
        icon: Icons.mark_email_read_outlined,
        title: 'No Invitations',
        message: 'Tap Invite Staff to generate email + QR onboarding links.',
        actionLabel: 'Invite Staff',
        onAction: _showInviteDialog,
      );
    }
    return ListView.builder(
      padding: const EdgeInsets.fromLTRB(16, 12, 16, 88),
      itemCount: _invitations.length,
      itemBuilder: (ctx, idx) {
        final inv = _invitations[idx];
        final st = (inv['status'] ?? 'PENDING').toString();
        return Padding(
          padding: const EdgeInsets.only(bottom: 10),
          child: VahanCard(
            padding: const EdgeInsets.all(14),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Expanded(
                      child: Text((inv['full_name'] ?? 'Staff').toString(),
                          style: const TextStyle(fontWeight: FontWeight.bold)),
                    ),
                    VahanStatusBadge.semantic(st),
                  ],
                ),
                const SizedBox(height: 4),
                Text(
                  '${inv['email'] ?? '-'} • Role: ${inv['role_name'] ?? inv['role_id'] ?? '-'}',
                  style: const TextStyle(fontSize: 12, color: Colors.grey),
                ),
                if (st.toUpperCase() == 'PENDING') ...[
                  const SizedBox(height: 8),
                  Wrap(
                    spacing: 8,
                    children: [
                      OutlinedButton.icon(
                        onPressed: () async {
                          try {
                            final res = await ref
                                .read(apiClientProvider)
                                .dio
                                .post(
                                    '/api/v1/iam/invitations/${inv['id']}/generate-qr');
                            final payload = res.data is Map
                                ? (res.data['qr_token'] ??
                                        res.data['invite_url'] ??
                                        '')
                                    .toString()
                                : '';
                            if (mounted && payload.isNotEmpty) {
                              _showQrModal(
                                  (inv['full_name'] ?? 'Staff').toString(),
                                  payload);
                            }
                          } catch (e) {
                            if (mounted) {
                              ScaffoldMessenger.of(context).showSnackBar(
                                SnackBar(
                                    content:
                                        Text(ApiException.fromDio(e).message)),
                              );
                            }
                          }
                        },
                        icon: const Icon(Icons.qr_code_2, size: 16),
                        label: const Text('Show QR'),
                      ),
                      TextButton(
                        onPressed: () async {
                          try {
                            await ref.read(apiClientProvider).dio.post(
                                '/api/v1/iam/invitations/${inv['id']}/resend');
                            await _load();
                          } catch (_) {}
                        },
                        child: const Text('Resend'),
                      ),
                      TextButton(
                        onPressed: () async {
                          try {
                            await ref.read(apiClientProvider).dio.post(
                                '/api/v1/iam/invitations/${inv['id']}/revoke');
                            await _load();
                          } catch (_) {}
                        },
                        child: const Text('Revoke',
                            style: TextStyle(color: AppColors.statusRed)),
                      ),
                    ],
                  ),
                ],
              ],
            ),
          ),
        );
      },
    );
  }

  Widget _buildRolesTab() {
    if (_roles.isEmpty) {
      return const EmptyStateWidget(
        icon: Icons.admin_panel_settings_outlined,
        title: 'No Roles Found',
        message: 'Company RBAC roles will appear here.',
      );
    }
    return ListView.builder(
      padding: const EdgeInsets.fromLTRB(16, 12, 16, 88),
      itemCount: _roles.length,
      itemBuilder: (ctx, idx) {
        final r = _roles[idx];
        final perms = r['permissions'] is List
            ? (r['permissions'] as List)
            : (r['permission_codes'] is List
                ? (r['permission_codes'] as List)
                : const []);
        return Padding(
          padding: const EdgeInsets.only(bottom: 10),
          child: VahanCard(
            padding: const EdgeInsets.all(14),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Expanded(
                      child: Text((r['name'] ?? 'Role').toString(),
                          style: const TextStyle(fontWeight: FontWeight.bold)),
                    ),
                    VahanStatusBadge(
                      label: r['is_system'] == true ? 'SYSTEM' : 'CUSTOM',
                      color: r['is_system'] == true
                          ? AppColors.statusBlue
                          : AppColors.primary,
                    ),
                  ],
                ),
                if (r['description'] != null) ...[
                  const SizedBox(height: 4),
                  Text(r['description'].toString(),
                      style: const TextStyle(fontSize: 12, color: Colors.grey)),
                ],
                const SizedBox(height: 6),
                Text(
                  'Users: ${r['user_count'] ?? 0} • ${perms.length} permissions granted',
                  style: const TextStyle(
                      fontSize: 12,
                      color: AppColors.primary,
                      fontWeight: FontWeight.w600),
                ),
              ],
            ),
          ),
        );
      },
    );
  }
}
