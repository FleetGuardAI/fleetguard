import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:mobile_scanner/mobile_scanner.dart';
import 'package:permission_handler/permission_handler.dart';

import '../../../../core/config/theme/app_colors.dart';
import '../../../../core/services/permission_service.dart';
import '../../../../core/storage/secure_storage.dart';
import '../../data/auth_repository.dart';

class QrScanScreen extends ConsumerStatefulWidget {
  const QrScanScreen({
    super.key,
    this.requestCameraPermissionOnInit = true,
  });

  final bool requestCameraPermissionOnInit;

  @override
  ConsumerState<QrScanScreen> createState() => _QrScanScreenState();
}

class _QrScanScreenState extends ConsumerState<QrScanScreen> with SingleTickerProviderStateMixin {
  late final TabController _tabController;
  final MobileScannerController _controller = MobileScannerController();
  final TextEditingController _codeController = TextEditingController();

  bool _isProcessing = false;
  bool _cameraChecked = false;
  bool _cameraGranted = false;
  bool _cameraPermanentlyDenied = false;

  String? _confirmedOrgName;
  String? _confirmedInviteCode;

  @override
  void initState() {
    super.initState();
    _tabController = TabController(length: 2, vsync: this);
    if (widget.requestCameraPermissionOnInit) {
      _checkCameraPermission();
    } else {
      _cameraChecked = true;
      _cameraGranted = false;
    }
  }

  Future<void> _checkCameraPermission() async {
    try {
      final status = await PermissionService.requestPermission(Permission.camera);
      if (!mounted) return;
      setState(() {
        _cameraChecked = true;
        _cameraGranted = status.isGranted;
        _cameraPermanentlyDenied = status.isPermanentlyDenied;
      });
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _cameraChecked = true;
        _cameraGranted = false;
      });
    }
  }

  void _onDetect(BarcodeCapture capture) {
    if (_isProcessing || _confirmedInviteCode != null) return;
    for (final barcode in capture.barcodes) {
      final raw = barcode.rawValue;
      if (raw != null && raw.trim().isNotEmpty) {
        _processInviteInput(raw);
        break;
      }
    }
  }

  bool _isShortInviteInput(String raw) {
    final trimmed = raw.trim();
    if (trimmed.contains('token=') || trimmed.startsWith('fg_invite_')) {
      return false;
    }
    if (trimmed.contains('code=')) {
      return true;
    }
    final cleaned = AuthRepository.extractInviteCode(trimmed);
    return cleaned.length >= 6 && cleaned.length <= 12;
  }

  Future<void> _processInviteInput(String rawInput) async {
    final trimmed = rawInput.trim();
    if (trimmed.isEmpty || _isProcessing) return;

    setState(() => _isProcessing = true);

    try {
      final repo = ref.read(authRepositoryProvider);

      if (_isShortInviteInput(trimmed)) {
        final code = AuthRepository.extractInviteCode(trimmed);
        final res = await repo.validateDriverInviteCode(code);
        if (!mounted) return;

        if (res['valid'] == true) {
          final orgName = res['org_name']?.toString() ?? 'Fleet Partner';
          final canonicalCode = res['invite_code']?.toString() ?? code;
          await SecureStorage.setCompanyName(orgName);
          if (!mounted) return;
          setState(() {
            _isProcessing = false;
            _confirmedOrgName = orgName;
            _confirmedInviteCode = canonicalCode;
          });
          return;
        }
        setState(() => _isProcessing = false);
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text('Invalid, expired, or revoked invite code.'),
            backgroundColor: AppColors.error,
          ),
        );
        return;
      }

      // Legacy token QR resolution flow
      final phone = await SecureStorage.getPhoneNumber();
      final response = await repo.resolveQr(trimmed, phone);

      if (!mounted) return;

      if (response['valid'] != true) {
        setState(() => _isProcessing = false);
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(response['message'] ?? 'Invalid, expired, or revoked fleet QR code.'),
            backgroundColor: AppColors.error,
          ),
        );
        return;
      }

      final action = response['action']?.toString() ?? 'VERIFY_PHONE';
      final companyName = response['company_name']?.toString() ?? 'Fleet Partner';
      final companyId = response['company_id'];
      final inviteToken = response['invite_token']?.toString() ?? trimmed;

      if (companyName.isNotEmpty) {
        await SecureStorage.setCompanyName(companyName);
      }
      if (inviteToken.isNotEmpty) {
        await SecureStorage.setInviteToken(inviteToken);
      }
      if (companyId != null && companyId is int) {
        await SecureStorage.setCompanyId(companyId);
      }

      if (!mounted) return;

      if (action == 'LOGIN') {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text('Welcome back to $companyName!'), backgroundColor: AppColors.success));
        context.go('/dashboard');
      } else if (action == 'CONFIRM_SWITCH') {
        context.push(
          '/auth/fleet-mismatch',
          extra: {
            'current_company_name': response['current_company_name'] ?? 'Current Fleet',
            'target_company_name': response['target_company_name'] ?? companyName,
            'target_company_id': response['target_company_id'] ?? companyId,
            'invite_token': inviteToken,
          },
        );
      } else if (action == 'TRANSFER_PENDING') {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text('A fleet transfer is already pending approval by the fleet manager.'),
            backgroundColor: AppColors.warning,
          ),
        );
        context.go('/auth/pending-approval');
      } else if (action == 'PENDING_DOCUMENTS') {
        context.go('/auth/profile');
      } else if (action == 'PENDING_APPROVAL') {
        context.go('/auth/pending-approval');
      } else {
        context.go('/auth/phone-verify', extra: {'company_name': companyName, 'invite_token': inviteToken});
      }
    } catch (e) {
      if (!mounted) return;
      setState(() => _isProcessing = false);
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(e.toString().replaceFirst('Exception: ', '')),
          backgroundColor: AppColors.error,
        ),
      );
    }
  }

  @override
  void dispose() {
    _tabController.dispose();
    _controller.dispose();
    _codeController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    if (_confirmedInviteCode != null && _confirmedOrgName != null) {
      return Scaffold(
        appBar: AppBar(title: const Text('Confirm Fleet'), centerTitle: true),
        body: SafeArea(
          child: Padding(
            padding: const EdgeInsets.all(24),
            child: Column(
              mainAxisAlignment: MainAxisAlignment.center,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Container(
                  padding: const EdgeInsets.all(24),
                  decoration: BoxDecoration(
                    color: Colors.white,
                    borderRadius: BorderRadius.circular(20),
                    border: Border.all(color: AppColors.primary.withValues(alpha: 0.25)),
                  ),
                  child: Column(
                    children: [
                      const CircleAvatar(
                        radius: 34,
                        backgroundColor: AppColors.mutedGreen,
                        child: Icon(Icons.verified_rounded, color: AppColors.primary, size: 38),
                      ),
                      const SizedBox(height: 16),
                      const Text(
                        'FLEET INVITE VERIFIED',
                        style: TextStyle(
                          fontSize: 12,
                          letterSpacing: 1.2,
                          fontWeight: FontWeight.w700,
                          color: AppColors.coolGray,
                        ),
                      ),
                      const SizedBox(height: 8),
                      Text(
                        _confirmedOrgName!,
                        key: const Key('driver_confirmed_org_name'),
                        textAlign: TextAlign.center,
                        style: const TextStyle(
                          fontSize: 22,
                          fontWeight: FontWeight.w800,
                          color: AppColors.deepGraphite,
                        ),
                      ),
                      const SizedBox(height: 8),
                      Chip(
                        label: Text(
                          'Code: $_confirmedInviteCode',
                          style: const TextStyle(
                            fontWeight: FontWeight.w700,
                            color: AppColors.primaryDark,
                          ),
                        ),
                        backgroundColor: AppColors.mutedGreen,
                      ),
                      const SizedBox(height: 10),
                      const Text(
                        'Verify your mobile number via OTP to join this fleet and upload KYC documents.',
                        textAlign: TextAlign.center,
                        style: TextStyle(color: AppColors.coolGray, fontSize: 13.5, height: 1.4),
                      ),
                    ],
                  ),
                ),
                const SizedBox(height: 24),
                ElevatedButton.icon(
                  key: const Key('driver_confirm_join_continue_button'),
                  onPressed: () => context.go(
                    '/auth/phone-verify',
                    extra: {
                      'company_name': _confirmedOrgName,
                      'invite_code': _confirmedInviteCode,
                    },
                  ),
                  style: ElevatedButton.styleFrom(
                    backgroundColor: AppColors.primary,
                    foregroundColor: Colors.white,
                    padding: const EdgeInsets.symmetric(vertical: 16),
                  ),
                  icon: const Icon(Icons.phone_android_rounded),
                  label: const Text('Continue to Mobile OTP'),
                ),
                const SizedBox(height: 12),
                TextButton(
                  onPressed: () => setState(() {
                    _confirmedOrgName = null;
                    _confirmedInviteCode = null;
                  }),
                  child: const Text('Scan or Enter Different Code'),
                ),
              ],
            ),
          ),
        ),
      );
    }

    return Scaffold(
      appBar: AppBar(
        title: const Text('Join a Fleet'),
        centerTitle: true,
        bottom: TabBar(
          controller: _tabController,
          labelColor: AppColors.primary,
          indicatorColor: AppColors.primary,
          tabs: const [
            Tab(icon: Icon(Icons.qr_code_scanner_rounded), text: 'Scan QR'),
            Tab(icon: Icon(Icons.pin_outlined), text: 'Enter 8-Char Code'),
          ],
        ),
      ),
      body: Stack(
        children: [
          TabBarView(
            controller: _tabController,
            children: [
              _buildScannerTab(),
              _buildManualCodeTab(),
            ],
          ),
          if (_isProcessing)
            Container(
              color: Colors.black.withValues(alpha: 0.55),
              child: Center(
                child: Container(
                  padding: const EdgeInsets.symmetric(horizontal: 28, vertical: 22),
                  decoration: BoxDecoration(color: Colors.white, borderRadius: BorderRadius.circular(16)),
                  child: const Column(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      CircularProgressIndicator(color: AppColors.primary),
                      SizedBox(height: 16),
                      Text(
                        'Verifying Fleet Invite...',
                        style: TextStyle(color: AppColors.deepGraphite, fontWeight: FontWeight.w700, fontSize: 15),
                      ),
                    ],
                  ),
                ),
              ),
            ),
        ],
      ),
    );
  }

  Widget _buildScannerTab() {
    if (!_cameraChecked) {
      return const Center(child: CircularProgressIndicator());
    }
    if (!_cameraGranted) {
      return Center(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Column(
            mainAxisAlignment: MainAxisAlignment.center,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              const Icon(Icons.no_photography_outlined, size: 64, color: AppColors.coolGray),
              const SizedBox(height: 16),
              const Text(
                'Camera permission is needed to scan the Fleet QR code.',
                textAlign: TextAlign.center,
                style: TextStyle(fontSize: 16, fontWeight: FontWeight.w700),
              ),
              const SizedBox(height: 8),
              const Text(
                'Allow camera access or enter the 8-character code you received on WhatsApp.',
                textAlign: TextAlign.center,
                style: TextStyle(color: AppColors.coolGray, fontSize: 13.5),
              ),
              const SizedBox(height: 24),
              ElevatedButton.icon(
                onPressed: _cameraPermanentlyDenied ? PermissionService.openSettings : _checkCameraPermission,
                icon: const Icon(Icons.camera_alt_rounded),
                label: Text(_cameraPermanentlyDenied ? 'Open App Settings' : 'Allow Camera Permission'),
              ),
              const SizedBox(height: 12),
              OutlinedButton.icon(
                onPressed: () => _tabController.animateTo(1),
                icon: const Icon(Icons.pin_outlined),
                label: const Text('Enter 8-Char Code Instead'),
              ),
            ],
          ),
        ),
      );
    }

    return Stack(
      children: [
        MobileScanner(controller: _controller, onDetect: _onDetect),
        Center(
          child: Container(
            width: 260,
            height: 260,
            decoration: BoxDecoration(
              border: Border.all(color: AppColors.primaryLight, width: 4),
              borderRadius: BorderRadius.circular(20),
            ),
          ),
        ),
        Positioned(
          bottom: 28,
          left: 20,
          right: 20,
          child: Column(
            children: [
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 14),
                decoration: BoxDecoration(
                  color: Colors.white.withValues(alpha: 0.94),
                  borderRadius: BorderRadius.circular(16),
                ),
                child: const Row(
                  children: [
                    Icon(Icons.qr_code_2_rounded, color: AppColors.primary, size: 28),
                    SizedBox(width: 12),
                    Expanded(
                      child: Text(
                        'Point camera at your Fleet Manager QR or switch to "Enter 8-Char Code"',
                        style: TextStyle(color: AppColors.deepGraphite, fontSize: 13, fontWeight: FontWeight.w600),
                      ),
                    ),
                  ],
                ),
              ),
            ],
          ),
        ),
      ],
    );
  }

  Widget _buildManualCodeTab() {
    return SingleChildScrollView(
      padding: const EdgeInsets.all(24),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const SizedBox(height: 12),
          const Text(
            'Enter Fleet Invite Code',
            style: TextStyle(fontSize: 20, fontWeight: FontWeight.w800, color: AppColors.deepGraphite),
          ),
          const SizedBox(height: 8),
          const Text(
            'Type the 8-character code shared by your fleet owner on WhatsApp (or paste the join link).',
            style: TextStyle(color: AppColors.coolGray, fontSize: 13.5, height: 1.4),
          ),
          const SizedBox(height: 24),
          TextField(
            key: const Key('driver_invite_code_input'),
            controller: _codeController,
            textCapitalization: TextCapitalization.characters,
            style: const TextStyle(fontSize: 20, fontWeight: FontWeight.w800, letterSpacing: 2.5),
            decoration: const InputDecoration(
              labelText: '8-Character Invite Code',
              hintText: 'e.g. VAHAN824',
              prefixIcon: Icon(Icons.confirmation_number_outlined),
            ),
            onSubmitted: (_) => _processInviteInput(_codeController.text),
          ),
          const SizedBox(height: 20),
          ElevatedButton.icon(
            key: const Key('driver_verify_invite_code_button'),
            style: ElevatedButton.styleFrom(
              backgroundColor: AppColors.primary,
              foregroundColor: Colors.white,
              padding: const EdgeInsets.symmetric(vertical: 15),
            ),
            onPressed: _isProcessing ? null : () => _processInviteInput(_codeController.text),
            icon: const Icon(Icons.verified_outlined),
            label: const Text('Verify Fleet Code'),
          ),
        ],
      ),
    );
  }
}
