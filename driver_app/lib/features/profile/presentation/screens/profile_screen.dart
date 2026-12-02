import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../../core/config/theme/app_colors.dart';
import '../../../../core/services/auth_service.dart';
import '../../../../core/storage/secure_storage.dart';
import '../../../../core/widgets/vahan_widgets.dart';
import '../../../auth/data/auth_repository.dart';

class ProfileScreen extends ConsumerStatefulWidget {
  const ProfileScreen({super.key});

  @override
  ConsumerState<ProfileScreen> createState() => _ProfileScreenState();
}

class _ProfileScreenState extends ConsumerState<ProfileScreen> {
  Map<String, dynamic>? _profile;
  bool _loading = true;
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final data = await ref.read(authRepositoryProvider).getProfile();
      if (!mounted) return;
      setState(() {
        _profile = data;
        _loading = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _error = e.toString().replaceFirst('Exception: ', '');
        _loading = false;
      });
    }
  }

  Future<void> _editProfileSheet() async {
    final nameCtrl = TextEditingController(text: _profile?['name']?.toString() ?? '');
    final emergencyCtrl = TextEditingController(text: _profile?['emergency_contact']?.toString() ?? '');
    final addressCtrl = TextEditingController(text: _profile?['address']?.toString() ?? '');
    bool saving = false;

    await VahanBottomSheet.show(
      context,
      title: 'Update Profile',
      subtitle: 'Keep your emergency contact and address up to date.',
      child: StatefulBuilder(
        builder: (ctx, setSheetState) => Column(
          children: [
            TextField(
              controller: nameCtrl,
              decoration: const InputDecoration(labelText: 'Full Name', prefixIcon: Icon(Icons.person_outline)),
            ),
            const SizedBox(height: 12),
            TextField(
              controller: emergencyCtrl,
              keyboardType: TextInputType.phone,
              decoration: const InputDecoration(
                labelText: 'Emergency Contact Phone',
                prefixIcon: Icon(Icons.contact_phone_outlined),
              ),
            ),
            const SizedBox(height: 12),
            TextField(
              controller: addressCtrl,
              maxLines: 2,
              decoration: const InputDecoration(labelText: 'Home Address', prefixIcon: Icon(Icons.home_outlined)),
            ),
            const SizedBox(height: 18),
            PrimaryButton(
              label: 'Save Changes',
              isLoading: saving,
              onPressed: () async {
                setSheetState(() => saving = true);
                try {
                  await ref.read(authRepositoryProvider).updateProfile({
                    if (nameCtrl.text.trim().isNotEmpty) 'name': nameCtrl.text.trim(),
                    if (emergencyCtrl.text.trim().isNotEmpty) 'emergency_contact': emergencyCtrl.text.trim(),
                    if (addressCtrl.text.trim().isNotEmpty) 'address': addressCtrl.text.trim(),
                  });
                  if (!mounted || !ctx.mounted) return;
                  Navigator.pop(ctx);
                  await _load();
                  if (!mounted) return;
                  ScaffoldMessenger.of(
                    context,
                  ).showSnackBar(const SnackBar(content: Text('Profile updated'), backgroundColor: AppColors.success));
                } catch (e) {
                  if (ctx.mounted) setSheetState(() => saving = false);
                  if (mounted) {
                    ScaffoldMessenger.of(
                      context,
                    ).showSnackBar(SnackBar(content: Text('Update failed: $e'), backgroundColor: AppColors.error));
                  }
                }
              },
            ),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final name = _profile?['name']?.toString() ?? 'Driver Partner';
    final phone = _profile?['phone_number']?.toString() ?? '';
    final company = _profile?['company_name']?.toString() ?? 'THE VAHAN Fleet';
    final vStatus = _profile?['verification_status']?.toString() ?? 'PENDING_APPROVAL';
    final dStatus = _profile?['status']?.toString() ?? 'ACTIVE';
    final license = _profile?['license_number']?.toString() ?? 'Not set';
    final licenseExpiry = _profile?['license_valid_until']?.toString() ?? 'Not recorded';

    return Scaffold(
      appBar: VahanAppHeader(
        title: 'Driver Profile',
        showBack: true,
        actions: [
          IconButton(
            icon: const Icon(Icons.edit_outlined),
            tooltip: 'Edit Profile',
            onPressed: _profile == null ? null : _editProfileSheet,
          ),
        ],
      ),
      body: _loading
          ? const LoadingState(message: 'Loading driver profile...')
          : _error != null
          ? ErrorState(message: _error!, onRetry: _load)
          : RefreshIndicator(
              onRefresh: _load,
              child: ListView(
                padding: const EdgeInsets.all(16),
                children: [
                  InformationCard(
                    gradient: AppColors.heroCardGradient,
                    child: Row(
                      children: [
                        CircleAvatar(
                          radius: 30,
                          backgroundColor: Colors.white.withValues(alpha: 0.2),
                          child: Text(
                            name.isNotEmpty ? name[0].toUpperCase() : 'D',
                            style: const TextStyle(color: Colors.white, fontSize: 24, fontWeight: FontWeight.w800),
                          ),
                        ),
                        const SizedBox(width: 14),
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(
                                name,
                                style: const TextStyle(color: Colors.white, fontSize: 18, fontWeight: FontWeight.w800),
                              ),
                              const SizedBox(height: 2),
                              Text(
                                company,
                                style: TextStyle(color: Colors.white.withValues(alpha: 0.85), fontSize: 13),
                              ),
                              if (phone.isNotEmpty)
                                Text(
                                  phone,
                                  style: TextStyle(color: Colors.white.withValues(alpha: 0.78), fontSize: 12.5),
                                ),
                            ],
                          ),
                        ),
                      ],
                    ),
                  ),
                  const SizedBox(height: 14),
                  InformationCard(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        const Text(
                          'Verification & Account Status',
                          style: TextStyle(fontWeight: FontWeight.w700, fontSize: 15),
                        ),
                        const SizedBox(height: 10),
                        Wrap(
                          spacing: 8,
                          runSpacing: 8,
                          children: [StatusBadge.fromStatus(vStatus), StatusBadge.fromStatus(dStatus)],
                        ),
                        const Divider(height: 24),
                        _InfoRow(label: 'Driving License No.', value: license),
                        const SizedBox(height: 8),
                        _InfoRow(label: 'License Valid Until', value: licenseExpiry),
                        const SizedBox(height: 8),
                        _InfoRow(
                          label: 'Emergency Contact',
                          value: _profile?['emergency_contact']?.toString() ?? 'Not added',
                        ),
                        const SizedBox(height: 8),
                        _InfoRow(label: 'Safety Score', value: '${_profile?['safety_score'] ?? 100}%'),
                      ],
                    ),
                  ),
                  const SizedBox(height: 14),
                  SecondaryButton(
                    label: 'View My KYC Documents',
                    icon: Icons.folder_shared_outlined,
                    onPressed: () => context.push('/documents'),
                  ),
                  const SizedBox(height: 10),
                  SecondaryButton(
                    label: 'Switch Fleet via QR Code',
                    icon: Icons.qr_code_scanner_rounded,
                    onPressed: () => context.push('/auth/qr-scan'),
                  ),
                  const SizedBox(height: 10),
                  SecondaryButton(
                    label: 'Sign Out',
                    icon: Icons.logout_rounded,
                    color: AppColors.error,
                    onPressed: () async {
                      final ok = await ConfirmationDialog.show(
                        context,
                        title: 'Sign Out?',
                        message: 'Live tracking will stop and local offline cache will be cleared.',
                        confirmLabel: 'Sign Out',
                        isDanger: true,
                      );
                      if (ok && mounted) {
                        await SecureStorage.setDutyStatus('OFF_DUTY');
                        await ref.read(authServiceProvider).logout();
                      }
                    },
                  ),
                ],
              ),
            ),
    );
  }
}

class _InfoRow extends StatelessWidget {
  const _InfoRow({required this.label, required this.value});
  final String label;
  final String value;

  @override
  Widget build(BuildContext context) {
    return Row(
      children: [
        Expanded(
          child: Text(label, style: const TextStyle(color: AppColors.coolGray, fontSize: 13)),
        ),
        Text(
          value,
          style: const TextStyle(color: AppColors.ink, fontWeight: FontWeight.w600, fontSize: 13.5),
        ),
      ],
    );
  }
}
