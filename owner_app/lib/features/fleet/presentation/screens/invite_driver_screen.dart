import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:qr_flutter/qr_flutter.dart';
import 'package:url_launcher/url_launcher.dart';

import '../../../../core/network/api_client.dart';
import '../../../../core/theme/app_colors.dart';
import '../../../../core/widgets/vahan_components.dart';
import '../../data/fleet_repository.dart';
import '../providers/fleet_provider.dart';

class InviteDriverScreen extends ConsumerStatefulWidget {
  const InviteDriverScreen({super.key});

  @override
  ConsumerState<InviteDriverScreen> createState() => _InviteDriverScreenState();
}

class _InviteDriverScreenState extends ConsumerState<InviteDriverScreen> {
  DriverInvite? _invite;
  int? _selectedVehicleId;
  bool _isLoading = false;
  String? _error;
  Timer? _expiryTimer;

  @override
  void initState() {
    super.initState();
    Future.microtask(() => _generateInvite());
    _expiryTimer = Timer.periodic(const Duration(minutes: 1), (_) {
      if (mounted) setState(() {});
    });
  }

  @override
  void dispose() {
    _expiryTimer?.cancel();
    super.dispose();
  }

  Future<void> _generateInvite({bool revokePrevious = false}) async {
    if (_isLoading) return;
    setState(() {
      _isLoading = true;
      _error = null;
    });

    try {
      final repo = ref.read(fleetRepositoryProvider);
      if (revokePrevious && _invite != null) {
        try {
          await repo.revokeDriverInvite(_invite!.inviteId);
        } catch (_) {}
      }
      final invite = await repo.createDriverInvite(
        vehicleId: _selectedVehicleId,
      );
      if (!mounted) return;
      setState(() {
        _invite = invite;
        _isLoading = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _error = e is ApiException ? e.message : ApiException.fromDio(e).message;
        _isLoading = false;
      });
    }
  }

  String _formatExpiry(DateTime expiresAt) {
    final diff = expiresAt.toUtc().difference(DateTime.now().toUtc());
    if (diff.isNegative) {
      return 'Expired — tap Regenerate QR';
    }
    final hours = diff.inHours;
    final minutes = diff.inMinutes.remainder(60);
    if (hours > 0) {
      return 'Expires in ${hours}h ${minutes}m';
    }
    return 'Expires in ${minutes.clamp(1, 59)}m';
  }

  Future<void> _shareOnWhatsApp(DriverInvite invite) async {
    final waUri = Uri.parse(
      'https://wa.me/?text=${Uri.encodeComponent(invite.whatsappText)}',
    );
    try {
      if (await canLaunchUrl(waUri)) {
        final launched = await launchUrl(
          waUri,
          mode: LaunchMode.externalApplication,
        );
        if (launched) return;
      }
    } catch (_) {}

    final smsUri = Uri(
      scheme: 'sms',
      queryParameters: {'body': invite.whatsappText},
    );
    try {
      if (await canLaunchUrl(smsUri)) {
        final launched = await launchUrl(smsUri);
        if (launched) return;
      }
    } catch (_) {}

    await Clipboard.setData(ClipboardData(text: invite.whatsappText));
    if (mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('WhatsApp unavailable — invite message copied to clipboard'),
        ),
      );
    }
  }

  Future<void> _copyInvite(DriverInvite invite) async {
    await Clipboard.setData(
      ClipboardData(text: 'Code: ${invite.inviteCode}\n${invite.shareUrl}'),
    );
    if (mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Invite code & link copied to clipboard'),
        ),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final vehiclesAsync = ref.watch(vehiclesProvider);
    final invite = _invite;

    return Scaffold(
      backgroundColor: isDark ? AppColors.darkBackground : AppColors.lightBackground,
      appBar: AppBar(
        title: const Text('Invite Driver'),
      ),
      body: SingleChildScrollView(
        padding: const EdgeInsets.fromLTRB(16, 16, 16, 32),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              'Onboard a Fleet Driver',
              style: Theme.of(context).textTheme.titleLarge?.copyWith(
                    fontWeight: FontWeight.w800,
                  ),
            ),
            const SizedBox(height: 6),
            Text(
              'Have the driver scan this QR code or enter the 8-character invite code sent via WhatsApp. They will verify OTP and upload KYC documents.',
              style: Theme.of(context).textTheme.bodySmall?.copyWith(height: 1.4),
            ),
            const SizedBox(height: 16),

            // Optional Vehicle Pre-Assignment
            VahanCard(
              padding: EdgeInsets.zero,
              child: ExpansionTile(
                key: const Key('invite_vehicle_assign_tile'),
                leading: const Icon(
                  Icons.local_shipping_outlined,
                  color: AppColors.primary,
                ),
                title: const Text(
                  'Pre-assign Vehicle (Optional)',
                  style: TextStyle(fontWeight: FontWeight.w700, fontSize: 14),
                ),
                subtitle: Text(
                  _selectedVehicleId == null
                      ? 'Optional: link invite to a specific truck'
                      : 'Linked to selected truck',
                  style: Theme.of(context).textTheme.bodySmall,
                ),
                childrenPadding: const EdgeInsets.fromLTRB(16, 0, 16, 16),
                children: [
                  vehiclesAsync.when(
                    loading: () => const LinearProgressIndicator(),
                    error: (_, __) => const Text(
                      'Could not load vehicles right now.',
                      style: TextStyle(fontSize: 12),
                    ),
                    data: (vehicles) => DropdownButtonFormField<int?>(
                      key: const Key('invite_vehicle_dropdown'),
                      value: vehicles.any((v) => v.id == _selectedVehicleId)
                          ? _selectedVehicleId
                          : null,
                      decoration: const InputDecoration(
                        labelText: 'Select Truck',
                      ),
                      items: [
                        const DropdownMenuItem<int?>(
                          value: null,
                          child: Text('No vehicle pre-assigned'),
                        ),
                        for (final v in vehicles)
                          DropdownMenuItem<int?>(
                            value: v.id,
                            child: Text(
                              '${v.licensePlate} • ${v.make} ${v.model}',
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                            ),
                          ),
                      ],
                      onChanged: _isLoading
                          ? null
                          : (val) {
                              setState(() => _selectedVehicleId = val);
                              _generateInvite(revokePrevious: _invite != null);
                            },
                    ),
                  ),
                ],
              ),
            ),
            const SizedBox(height: 16),

            // QR Code Card
            VahanCard(
              key: const Key('invite_qr_card'),
              padding: const EdgeInsets.all(20),
              child: _isLoading && invite == null
                  ? const Padding(
                      padding: EdgeInsets.symmetric(vertical: 48),
                      child: Column(
                        children: [
                          CircularProgressIndicator(),
                          SizedBox(height: 16),
                          Text('Generating driver invite QR...'),
                        ],
                      ),
                    )
                  : (_error != null && invite == null)
                      ? Column(
                          children: [
                            const Icon(
                              Icons.error_outline_rounded,
                              color: AppColors.error,
                              size: 44,
                            ),
                            const SizedBox(height: 10),
                            Text(
                              _error!,
                              textAlign: TextAlign.center,
                              style: const TextStyle(color: AppColors.error),
                            ),
                            const SizedBox(height: 14),
                            ElevatedButton.icon(
                              onPressed: () => _generateInvite(),
                              icon: const Icon(Icons.refresh_rounded),
                              label: const Text('Retry'),
                            ),
                          ],
                        )
                      : Column(
                          children: [
                            if (_isLoading)
                              const Padding(
                                padding: EdgeInsets.only(bottom: 12),
                                child: LinearProgressIndicator(),
                              ),
                            Container(
                              padding: const EdgeInsets.all(16),
                              decoration: BoxDecoration(
                                color: Colors.white,
                                borderRadius: BorderRadius.circular(20),
                                border: Border.all(color: AppColors.lightBorder),
                              ),
                              child: QrImageView(
                                data: invite!.qrPayload,
                                version: QrVersions.auto,
                                size: 200.0,
                                eyeStyle: const QrEyeStyle(
                                  eyeShape: QrEyeShape.square,
                                  color: Colors.black,
                                ),
                                dataModuleStyle: const QrDataModuleStyle(
                                  dataModuleShape: QrDataModuleShape.square,
                                  color: Colors.black,
                                ),
                              ),
                            ),
                            const SizedBox(height: 16),
                            Text(
                              'INVITE CODE',
                              style: Theme.of(context).textTheme.labelSmall?.copyWith(
                                    letterSpacing: 1.4,
                                    fontWeight: FontWeight.w700,
                                    color: AppColors.coolGray,
                                  ),
                            ),
                            const SizedBox(height: 6),
                            InkWell(
                              onTap: () => _copyInvite(invite),
                              borderRadius: BorderRadius.circular(12),
                              child: Container(
                                padding: const EdgeInsets.symmetric(
                                  horizontal: 20,
                                  vertical: 10,
                                ),
                                decoration: BoxDecoration(
                                  color: AppColors.softGreenTint,
                                  borderRadius: BorderRadius.circular(12),
                                  border: Border.all(
                                    color: AppColors.primary.withValues(alpha: 0.3),
                                  ),
                                ),
                                child: SelectableText(
                                  invite.inviteCode,
                                  key: const Key('invite_code_text'),
                                  style: const TextStyle(
                                    fontSize: 24,
                                    fontWeight: FontWeight.w800,
                                    letterSpacing: 3.0,
                                    color: AppColors.primary,
                                  ),
                                ),
                              ),
                            ),
                            if (invite.vehicleRegistration != null &&
                                invite.vehicleRegistration!.isNotEmpty) ...[
                              const SizedBox(height: 10),
                              VahanStatusBadge(
                                label: 'Pre-assigned: ${invite.vehicleRegistration}',
                                color: AppColors.info,
                                icon: Icons.local_shipping_outlined,
                              ),
                            ],
                            const SizedBox(height: 12),
                            Row(
                              mainAxisAlignment: MainAxisAlignment.center,
                              children: [
                                Icon(
                                  Icons.schedule_rounded,
                                  size: 16,
                                  color: invite.expiresAt
                                          .toUtc()
                                          .isBefore(DateTime.now().toUtc())
                                      ? AppColors.statusRed
                                      : AppColors.statusGreen,
                                ),
                                const SizedBox(width: 6),
                                Text(
                                  _formatExpiry(invite.expiresAt),
                                  key: const Key('invite_expiry_text'),
                                  style: TextStyle(
                                    fontWeight: FontWeight.w600,
                                    fontSize: 13,
                                    color: invite.expiresAt
                                            .toUtc()
                                            .isBefore(DateTime.now().toUtc())
                                        ? AppColors.statusRed
                                        : AppColors.statusGreen,
                                  ),
                                ),
                              ],
                            ),
                            const SizedBox(height: 10),
                            TextButton.icon(
                              key: const Key('invite_regenerate_qr_button'),
                              onPressed: _isLoading
                                  ? null
                                  : () => _generateInvite(revokePrevious: true),
                              icon: const Icon(Icons.refresh_rounded, size: 18),
                              label: const Text('Regenerate QR'),
                            ),
                          ],
                        ),
            ),
            const SizedBox(height: 18),

            // Share on WhatsApp Primary CTA
            ElevatedButton.icon(
              key: const Key('invite_whatsapp_share_button'),
              style: ElevatedButton.styleFrom(
                backgroundColor: AppColors.primary,
                foregroundColor: Colors.white,
                padding: const EdgeInsets.symmetric(vertical: 15),
              ),
              onPressed: invite == null ? null : () => _shareOnWhatsApp(invite),
              icon: const Icon(Icons.share_rounded),
              label: const Text(
                'Share on WhatsApp',
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
              ),
            ),
            const SizedBox(height: 10),

            // Copy Invite Code / Link Secondary CTA
            OutlinedButton.icon(
              key: const Key('invite_copy_button'),
              style: OutlinedButton.styleFrom(
                padding: const EdgeInsets.symmetric(vertical: 14),
              ),
              onPressed: invite == null ? null : () => _copyInvite(invite),
              icon: const Icon(Icons.copy_rounded),
              label: const Text(
                'Copy Invite Code / Link',
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
              ),
            ),
          ],
        ),
      ),
    );
  }
}
