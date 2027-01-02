import 'dart:async';
import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../../core/config/theme/app_colors.dart';
import '../../../../core/storage/secure_storage.dart';
import '../../../../core/utils/logger.dart';
import '../../../../core/utils/validators.dart';
import '../../../../l10n/driver_strings.dart';
import '../../../../theme/sc1_theme.dart';
import '../../data/auth_repository.dart';

class PhoneVerificationScreen extends ConsumerStatefulWidget {
  const PhoneVerificationScreen({
    super.key,
    this.companyName,
    this.inviteToken,
    this.inviteCode,
  });
  final String? companyName;
  final String? inviteToken;
  final String? inviteCode;

  @override
  ConsumerState<PhoneVerificationScreen> createState() => _PhoneVerificationScreenState();
}

class _PhoneVerificationScreenState extends ConsumerState<PhoneVerificationScreen> {
  final _phoneController = TextEditingController();
  final _otpController = TextEditingController();
  final _formKey = GlobalKey<FormState>();

  bool _otpSent = false;
  bool _isLoading = false;
  String? _reqId;
  int _countdown = 0;
  Timer? _timer;

  String _normalizedPhone() {
    final digits = _phoneController.text.trim().replaceAll(RegExp(r'\D'), '');
    if (digits.length == 10) {
      return '+91$digits';
    }
    if (digits.length == 12 && digits.startsWith('91')) {
      return '+$digits';
    }
    return _phoneController.text.trim();
  }

  void _executeFleetGuardVerification() async {
    try {
      final repo = ref.read(authRepositoryProvider);
      final phone = _normalizedPhone();
      final isShortInvite = widget.inviteCode != null && widget.inviteCode!.trim().isNotEmpty;
      final response = isShortInvite
          ? await repo.acceptDriverInvite(
              inviteCode: widget.inviteCode!.trim(),
              phoneNumber: phone,
              reqId: _reqId ?? 'widget-req',
              otpCode: _otpController.text.trim(),
            )
          : await repo.verifyOtp(
              phone,
              _reqId ?? 'widget-req',
              _otpController.text.trim(),
              widget.inviteToken,
            );

      final isMismatch = response['is_fleet_mismatch'] == true;
      final driverStatus = response['driver_status']?.toString();
      final verificationStatus = response['verification_status']?.toString();
      final onboardingState = response['onboarding_state']?.toString();
      final targetCompName =
          response['org_name']?.toString() ?? response['target_company_name']?.toString() ?? widget.companyName;
      final currentCompName = response['current_company_name']?.toString();

      await SecureStorage.setPhoneNumber(phone);
      if (response['access_token'] != null) {
        await SecureStorage.setAccessToken(response['access_token'].toString());
      }
      if (response['refresh_token'] != null) {
        await SecureStorage.setRefreshToken(response['refresh_token'].toString());
      }
      if (response['driver_id'] != null) {
        await SecureStorage.setDriverId(
          response['driver_id'] is int
              ? response['driver_id'] as int
              : int.tryParse(response['driver_id'].toString()) ?? 0,
        );
      }
      if (response['company_id'] != null) {
        await SecureStorage.setCompanyId(
          response['company_id'] is int
              ? response['company_id'] as int
              : int.tryParse(response['company_id'].toString()) ?? 0,
        );
      }
      if (response['name'] != null && response['name'].toString().isNotEmpty) {
        await SecureStorage.setDriverName(response['name'].toString());
      }
      if (driverStatus != null) {
        await SecureStorage.setDriverStatus(driverStatus);
      }
      if (verificationStatus != null) {
        await SecureStorage.setVerificationStatus(verificationStatus);
      }
      if (targetCompName != null && targetCompName.isNotEmpty) {
        await SecureStorage.setCompanyName(targetCompName);
      } else if (response['company_name'] != null && response['company_name'].toString().isNotEmpty) {
        await SecureStorage.setCompanyName(response['company_name'].toString());
      }
      if (widget.inviteToken != null && widget.inviteToken!.isNotEmpty) {
        await SecureStorage.setInviteToken(widget.inviteToken!);
      }

      if (!mounted) return;
      setState(() => _isLoading = false);

      // Rule: Suspended driver lockout
      if (driverStatus == 'SUSPENDED') {
        _showAccountStatusDialog(
          status: 'SUSPENDED',
          reason:
              response['rejection_reason']?.toString() ?? 'Your account has been suspended by the fleet administrator.',
        );
        return;
      }

      // Rule: Rejected verification allows re-uploading documents
      if (verificationStatus == 'REJECTED') {
        context.go('/auth/pending-approval');
        return;
      }

      // Rule: Fleet mismatch detected
      if (isMismatch) {
        context.push(
          '/auth/fleet-mismatch',
          extra: {
            'current_company_name': currentCompName ?? 'Current Fleet',
            'target_company_name': targetCompName ?? 'Target Fleet',
            'target_company_id': response['target_company_id'] ?? 0,
            'invite_token': widget.inviteToken ?? '',
          },
        );
        return;
      }

      // Rule: Registration or pending states
      if (isShortInvite && (onboardingState == 'PENDING_KYC' || verificationStatus == 'PENDING_DOCUMENTS')) {
        context.go('/auth/documents');
      } else if (response['is_new_driver'] == true || verificationStatus == 'PENDING_DOCUMENTS') {
        context.go('/auth/profile');
      } else if (verificationStatus == 'PENDING_APPROVAL') {
        context.go('/auth/pending-approval');
      } else {
        context.go('/dashboard');
      }
    } catch (e) {
      if (!mounted) return;
      setState(() => _isLoading = false);

      final errStr = e.toString();
      if (errStr.contains('scan a fleet QR') || errStr.contains('No driver profile found')) {
        _showNoFleetPromptDialog();
      } else {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Verification failed: $e'), backgroundColor: Theme.of(context).colorScheme.error),
        );
      }
    }
  }

  void _showNoFleetPromptDialog() {
    showDialog(
      context: context,
      barrierDismissible: false,
      builder: (ctx) => AlertDialog(
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(20)),
        title: const Row(
          children: [
            Icon(Icons.qr_code_scanner_rounded, color: AppColors.primary, size: 28),
            SizedBox(width: 10),
            Expanded(
              child: Text('Scan Fleet QR', style: TextStyle(fontSize: 18, fontWeight: FontWeight.bold)),
            ),
          ],
        ),
        content: const Text(
          'No existing driver account was found for this phone number. To join a fleet and start onboarding, please scan the official QR code provided by your fleet manager.',
          style: TextStyle(fontSize: 14, height: 1.4),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx),
            child: const Text('Cancel', style: TextStyle(color: AppColors.coolGray)),
          ),
          ElevatedButton(
            onPressed: () {
              Navigator.pop(ctx);
              context.push('/auth/qr-scan');
            },
            style: ElevatedButton.styleFrom(
              backgroundColor: AppColors.primary,
              foregroundColor: Colors.white,
              shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
            ),
            child: const Text('Scan QR Code'),
          ),
        ],
      ),
    );
  }

  void _showAccountStatusDialog({required String status, required String reason}) {
    showDialog(
      context: context,
      builder: (ctx) => AlertDialog(
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(20)),
        title: Row(
          children: [
            const Icon(Icons.warning_amber_rounded, color: AppColors.error, size: 28),
            const SizedBox(width: 10),
            Text('Account $status', style: const TextStyle(fontWeight: FontWeight.bold)),
          ],
        ),
        content: Text(
          'Your account has been $status by the fleet administrator.\n\n$reason',
          style: const TextStyle(fontSize: 14, height: 1.4),
        ),
        actions: [
          ElevatedButton(
            onPressed: () {
              Navigator.pop(ctx);
              context.go('/auth/login');
            },
            child: const Text('Back to Login'),
          ),
        ],
      ),
    );
  }

  void _startCountdown() {
    _countdown = 60;
    _timer?.cancel();
    _timer = Timer.periodic(const Duration(seconds: 1), (timer) {
      if (_countdown > 0) {
        setState(() {
          _countdown--;
        });
      } else {
        timer.cancel();
      }
    });
  }

  void _sendOtp() async {
    if (!_formKey.currentState!.validate()) return;

    setState(() => _isLoading = true);
    AppLogger.info('Server OTP request started');

    final String formattedMobile = _normalizedPhone();

    try {
      final repo = ref.read(authRepositoryProvider);
      final response = await repo.sendOtp(formattedMobile);
      if (!mounted) return;

      _reqId = response['req_id']?.toString();
      final demoOtp = response['demo_otp']?.toString();

      setState(() {
        _isLoading = false;
        _otpSent = true;
      });
      _startCountdown();

      if (mounted) {
        final msg = (demoOtp != null && demoOtp.isNotEmpty)
            ? 'OTP sent! (Demo OTP: $demoOtp)'
            : 'OTP sent to $formattedMobile';
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(msg)));
      }
    } catch (e) {
      AppLogger.error('Server OTP request failed', e);
      if (!mounted) return;
      setState(() => _isLoading = false);
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text('Failed: $e'), backgroundColor: Theme.of(context).colorScheme.error));
    }
  }

  void _resendOtp() async {
    if (_countdown > 0) return;

    if (_reqId == null) {
      ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('Cannot resend without Request ID.')));
      return;
    }

    setState(() => _isLoading = true);
    AppLogger.info('Server OTP resend started');

    try {
      final repo = ref.read(authRepositoryProvider);
      await repo.resendOtp(_reqId!);
      if (!mounted) return;

      setState(() => _isLoading = false);
      _startCountdown();

      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('OTP resent successfully')));
      }
    } catch (e) {
      AppLogger.error('Server OTP resend failed', e);
      if (!mounted) return;
      setState(() => _isLoading = false);
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Failed to resend: $e'), backgroundColor: Theme.of(context).colorScheme.error),
      );
    }
  }

  void _verifyOtp() async {
    if (_otpController.text.trim().length != 6) {
      ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('Invalid OTP length.')));
      return;
    }

    setState(() => _isLoading = true);
    _executeFleetGuardVerification();
  }

  @override
  void dispose() {
    _timer?.cancel();
    _phoneController.dispose();
    _otpController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final locale = ref.watch(driverLocaleProvider);
    final isHi = locale == DriverLocale.hi;

    return Scaffold(
      backgroundColor: SC1Colors.warmPaper,
      appBar: AppBar(
        backgroundColor: SC1Colors.graphite,
        foregroundColor: Colors.white,
        iconTheme: const IconThemeData(color: Colors.white),
        title: Text(
          isHi ? 'मोबाइल वेरिफिकेशन' : 'Phone Verification',
          style: SC1Typography.ui(
            fontSize: 17,
            fontWeight: FontWeight.w700,
            color: Colors.white,
          ),
        ),
        actions: [
          Padding(
            padding: const EdgeInsets.only(right: 12),
            child: Center(
              child: InkWell(
                onTap: () => ref.read(driverLocaleProvider.notifier).setLocale(
                      isHi ? DriverLocale.en : DriverLocale.hi,
                    ),
                borderRadius: BorderRadius.circular(6),
                child: Container(
                  padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
                  decoration: BoxDecoration(
                    color: SC1Colors.graphiteSurface,
                    borderRadius: BorderRadius.circular(6),
                    border: Border.all(color: SC1Colors.graphiteBorder),
                  ),
                  child: Text(
                    isHi ? 'English' : 'हिन्दी',
                    style: SC1Typography.ui(
                      fontSize: 11.5,
                      fontWeight: FontWeight.w600,
                      color: Colors.white,
                    ),
                  ),
                ),
              ),
            ),
          ),
        ],
      ),
      body: SafeArea(
        child: SingleChildScrollView(
          child: Padding(
            padding: const EdgeInsets.all(20.0),
            child: Container(
              padding: const EdgeInsets.all(20),
              decoration: SC1Theme.cardDecoration,
              child: Form(
                key: _formKey,
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      _otpSent
                          ? (isHi ? 'वेरिफिकेशन कोड डालें' : 'Enter Verification Code')
                          : (isHi ? 'मोबाइल नंबर वेरीफाई करें' : 'Verify Mobile Number'),
                      style: SC1Typography.ui(
                        fontSize: 20,
                        fontWeight: FontWeight.w700,
                        color: SC1Colors.textPrimary,
                      ),
                    ),
                    const SizedBox(height: 6),
                    Text(
                      _otpSent
                          ? (isHi
                              ? '${_normalizedPhone()} पर भेजा गया 6-अंकों का OTP डालें'
                              : 'Enter 6-digit OTP sent to ${_normalizedPhone()}')
                          : (widget.companyName != null && widget.companyName!.isNotEmpty)
                              ? (isHi
                                  ? 'फ्लीट से जुड़ रहे हैं: ${widget.companyName}'
                                  : 'Joining fleet: ${widget.companyName}')
                              : (isHi
                                  ? 'SC1 Driver में आपका स्वागत है'
                                  : 'Welcome back to SC1 Driver'),
                      style: SC1Typography.ui(
                        fontSize: 13.5,
                        color: SC1Colors.textMuted,
                      ),
                    ),
                    const SizedBox(height: 24),
                    if (!_otpSent) ...[
                      TextFormField(
                        controller: _phoneController,
                        keyboardType: TextInputType.phone,
                        decoration: InputDecoration(
                          labelText: isHi ? 'मोबाइल नंबर' : 'Mobile Number',
                          hintText: '9876543210',
                          prefixText: '+91 ',
                          prefixIcon: const Icon(Icons.phone_outlined, color: SC1Colors.graphite),
                        ),
                        validator: Validators.phoneNumber,
                      ),
                      const SizedBox(height: 20),
                      SizedBox(
                        width: double.infinity,
                        height: 48,
                        child: ElevatedButton(
                          style: ElevatedButton.styleFrom(
                            backgroundColor: SC1Colors.graphite,
                            foregroundColor: Colors.white,
                            shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
                          ),
                          onPressed: _isLoading ? null : _sendOtp,
                          child: _isLoading
                              ? const SizedBox(
                                  width: 20,
                                  height: 20,
                                  child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white),
                                )
                              : Text(
                                  isHi ? 'OTP भेजें' : 'Send OTP',
                                  style: SC1Typography.ui(
                                    fontSize: 14.5,
                                    fontWeight: FontWeight.w600,
                                    color: Colors.white,
                                  ),
                                ),
                        ),
                      ),
                    ] else ...[
                      TextFormField(
                        controller: _otpController,
                        keyboardType: TextInputType.number,
                        maxLength: 6,
                        textAlign: TextAlign.center,
                        style: SC1Typography.mono(fontSize: 24, letterSpacing: 8),
                        decoration: InputDecoration(
                          labelText: isHi ? '6-अंकों का OTP' : '6-Digit OTP',
                          hintText: '123456',
                        ),
                      ),
                      const SizedBox(height: 20),
                      SizedBox(
                        width: double.infinity,
                        height: 48,
                        child: ElevatedButton(
                          style: ElevatedButton.styleFrom(
                            backgroundColor: SC1Colors.graphite,
                            foregroundColor: Colors.white,
                            shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
                          ),
                          onPressed: _isLoading ? null : _verifyOtp,
                          child: _isLoading
                              ? const SizedBox(
                                  width: 20,
                                  height: 20,
                                  child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white),
                                )
                              : Text(
                                  isHi ? 'OTP वेरीफाई करें' : 'Verify OTP',
                                  style: SC1Typography.ui(
                                    fontSize: 14.5,
                                    fontWeight: FontWeight.w600,
                                    color: Colors.white,
                                  ),
                                ),
                        ),
                      ),
                      const SizedBox(height: 16),
                      Center(
                        child: Column(
                          children: [
                            if (_countdown > 0)
                              Text(
                                isHi
                                    ? '$_countdown सेकंड में OTP फिर भेजें'
                                    : 'Resend OTP in $_countdown s',
                                style: SC1Typography.ui(
                                  fontSize: 12.5,
                                  color: AppColors.coolGray,
                                ),
                              )
                            else
                            TextButton(onPressed: _isLoading ? null : _resendOtp, child: const Text('Resend OTP')),
                          TextButton(
                            onPressed: () => setState(() {
                              _otpSent = false;
                              _reqId = null;
                              _otpController.clear();
                              _countdown = 0;
                              _timer?.cancel();
                            }),
                            child: const Text('Change Phone Number'),
                          ),
                        ],
                      ),
                    ),
                  ],
                  if (!_otpSent &&
                      (widget.inviteToken == null || widget.inviteToken!.isEmpty) &&
                      (widget.inviteCode == null || widget.inviteCode!.isEmpty)) ...[
                    const SizedBox(height: 24),
                    const Divider(),
                    const SizedBox(height: 16),
                    Center(
                      child: TextButton.icon(
                        onPressed: () => context.push('/auth/qr-scan'),
                        icon: const Icon(Icons.qr_code_scanner, color: SC1Colors.graphite),
                        label: Text(
                          isHi ? 'नए ड्राइवर? QR स्कैन करके जुड़ें' : 'New Driver? Scan QR Code to Join',
                          style: SC1Typography.ui(
                            fontSize: 13.5,
                            fontWeight: FontWeight.w600,
                            color: SC1Colors.graphite,
                          ),
                        ),
                      ),
                    ),
                  ],
                ],
              ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}
