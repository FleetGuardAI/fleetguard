import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:mobile_scanner/mobile_scanner.dart';
import '../../../../core/network/api_client.dart';
import '../../../../core/services/auth_service.dart';
import '../../../../core/theme/app_colors.dart';

enum _AuthMode { password, otp, qr }

class LoginScreen extends ConsumerStatefulWidget {
  const LoginScreen({super.key});

  @override
  ConsumerState<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends ConsumerState<LoginScreen> {
  final MobileScannerController _scannerController = MobileScannerController();
  final _formKey = GlobalKey<FormState>();

  final _loginIdController = TextEditingController();
  final _passwordController = TextEditingController();
  final _otpIdController = TextEditingController();
  final _otpController = TextEditingController();
  final _manualQrController = TextEditingController();

  _AuthMode _mode = _AuthMode.password;
  bool _obscurePassword = true;
  bool _isLoading = false;
  bool _hasScanned = false;
  bool _otpSent = false;
  String? _reqId;
  String? _error;
  String? _infoMessage;

  int _countdown = 0;
  Timer? _timer;

  @override
  void dispose() {
    _timer?.cancel();
    _scannerController.dispose();
    _loginIdController.dispose();
    _passwordController.dispose();
    _otpIdController.dispose();
    _otpController.dispose();
    _manualQrController.dispose();
    super.dispose();
  }

  void _startCountdown() {
    _countdown = 60;
    _timer?.cancel();
    _timer = Timer.periodic(const Duration(seconds: 1), (timer) {
      if (!mounted) {
        timer.cancel();
        return;
      }
      if (_countdown > 0) {
        setState(() => _countdown--);
      } else {
        timer.cancel();
      }
    });
  }

  Future<void> _loginWithPassword() async {
    if (!(_formKey.currentState?.validate() ?? false)) return;
    final idText = _loginIdController.text.trim();
    final pwd = _passwordController.text;
    final isEmail = idText.contains('@');

    setState(() {
      _isLoading = true;
      _error = null;
      _infoMessage = null;
    });

    try {
      final api = ref.read(apiClientProvider).dio;
      final response = await api.post(
        '/api/v1/auth/login',
        data: {
          if (isEmail) 'email': idText else 'mobile_number': idText,
          'password': pwd,
          'remember_me': true,
          'platform': 'OWNER_APP',
        },
      );
      final data = Map<String, dynamic>.from(response.data as Map);
      await ref.read(authServiceProvider).persistLoginTokens(data);
      if (mounted) {
        context.go('/dashboard');
      }
    } on AuthForbiddenDriverException catch (e) {
      setState(() => _error = e.message);
    } catch (e) {
      setState(() => _error = ApiException.fromDio(e).message);
    } finally {
      if (mounted) setState(() => _isLoading = false);
    }
  }

  Future<void> _requestOtp() async {
    final identifier = _otpIdController.text.trim();
    if (identifier.isEmpty) {
      setState(() => _error = 'Enter your registered email or mobile number.');
      return;
    }

    setState(() {
      _isLoading = true;
      _error = null;
      _infoMessage = null;
    });

    try {
      final api = ref.read(apiClientProvider).dio;
      final res = await api.post(
        '/api/v1/auth/request-otp',
        data: {'identifier': identifier},
      );
      final reqId = res.data is Map ? res.data['req_id']?.toString() : null;
      if (reqId == null || reqId.isEmpty) {
        setState(() {
          _error = 'OTP service did not return a request reference. Please retry.';
        });
        return;
      }
      setState(() {
        _reqId = reqId;
        _otpSent = true;
        _infoMessage = res.data['message']?.toString() ??
            'Verification OTP sent to $identifier.';
      });
      _startCountdown();
    } catch (e) {
      setState(() => _error = ApiException.fromDio(e).message);
    } finally {
      if (mounted) setState(() => _isLoading = false);
    }
  }

  Future<void> _resendOtp() async {
    if (_countdown > 0) return;
    if (_reqId == null || _reqId!.isEmpty) {
      await _requestOtp();
      return;
    }

    setState(() {
      _isLoading = true;
      _error = null;
    });
    try {
      final api = ref.read(apiClientProvider).dio;
      final res = await api.post(
        '/api/v1/auth/resend-otp',
        data: {'req_id': _reqId, 'channel': 'SMS'},
      );
      setState(() {
        _infoMessage =
            res.data is Map ? (res.data['message']?.toString() ?? 'OTP resent.') : 'OTP resent.';
      });
      _startCountdown();
    } catch (e) {
      setState(() => _error = ApiException.fromDio(e).message);
    } finally {
      if (mounted) setState(() => _isLoading = false);
    }
  }

  Future<void> _verifyOtp() async {
    final identifier = _otpIdController.text.trim();
    final otp = _otpController.text.trim();
    if (_reqId == null || _reqId!.isEmpty) {
      setState(() => _error = 'Please request an OTP first.');
      return;
    }
    if (otp.length < 4) {
      setState(() => _error = 'Enter the OTP code sent to your device.');
      return;
    }

    setState(() {
      _isLoading = true;
      _error = null;
    });
    try {
      final api = ref.read(apiClientProvider).dio;
      final res = await api.post(
        '/api/v1/auth/verify-otp',
        data: {
          'identifier': identifier,
          'req_id': _reqId,
          'code': otp,
        },
      );
      final data = Map<String, dynamic>.from(res.data as Map);
      await ref.read(authServiceProvider).persistLoginTokens(data);
      if (mounted) {
        context.go('/dashboard');
      }
    } on AuthForbiddenDriverException catch (e) {
      setState(() => _error = e.message);
    } catch (e) {
      setState(() => _error = ApiException.fromDio(e).message);
    } finally {
      if (mounted) setState(() => _isLoading = false);
    }
  }

  Future<void> _loginWithQrToken(String rawPayload) async {
    if (_hasScanned) return;
    final trimmed = rawPayload.trim();
    if (trimmed.isEmpty) {
      setState(() => _error = 'Scanned QR payload is empty.');
      return;
    }

    setState(() {
      _hasScanned = true;
      _isLoading = true;
      _error = null;
      _infoMessage = null;
    });

    try {
      final api = ref.read(apiClientProvider).dio;
      // Support both Owner pairing QR tokens and Staff invite QR URIs
      if (trimmed.startsWith('vahan://staff-invite')) {
        final uri = Uri.tryParse(trimmed);
        final qrToken = uri?.queryParameters['token'] ?? trimmed;
        final previewRes = await api.get(
          '/api/v1/iam/invitations/preview',
          queryParameters: {'qr_token': qrToken},
        );
        final valid = previewRes.data is Map && previewRes.data['valid'] == true;
        if (!valid) {
          setState(() {
            _error = 'Staff invitation QR is invalid or expired.';
            _hasScanned = false;
          });
          return;
        }
        if (mounted) {
          final pwd = await _promptStaffPassword(
            companyName: previewRes.data['company_name']?.toString() ?? 'Company',
            roleName: previewRes.data['role_name']?.toString() ?? 'Staff',
          );
          if (pwd == null) {
            setState(() => _hasScanned = false);
            return;
          }
          final verifyRes = await api.post(
            '/api/v1/iam/invitations/qr-verify',
            data: {'qr_token': qrToken, 'password': pwd},
          );
          await ref
              .read(authServiceProvider)
              .persistLoginTokens(Map<String, dynamic>.from(verifyRes.data as Map));
          if (mounted) context.go('/dashboard');
          return;
        }
      }

      final response = await api.post(
        '/api/v1/auth/owner-qr/verify',
        data: {'pairing_token': trimmed},
      );
      await ref
          .read(authServiceProvider)
          .persistLoginTokens(Map<String, dynamic>.from(response.data as Map));
      if (mounted) {
        context.go('/dashboard');
      }
    } on AuthForbiddenDriverException catch (e) {
      setState(() {
        _error = e.message;
        _hasScanned = false;
      });
    } catch (e) {
      final msg = ApiException.fromDio(e).message;
      setState(() {
        if (msg.toLowerCase().contains('expired')) {
          _error = 'QR code expired. Generate a fresh QR in Web Dashboard.';
        } else {
          _error = msg;
        }
      });
      Future.delayed(const Duration(seconds: 2), () {
        if (mounted) setState(() => _hasScanned = false);
      });
    } finally {
      if (mounted) setState(() => _isLoading = false);
    }
  }

  Future<String?> _promptStaffPassword({
    required String companyName,
    required String roleName,
  }) async {
    final ctrl = TextEditingController();
    final key = GlobalKey<FormState>();
    final pwd = await showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Activate Staff Access'),
        content: Form(
          key: key,
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text('Join $companyName as $roleName'),
              const SizedBox(height: 12),
              TextFormField(
                controller: ctrl,
                obscureText: true,
                decoration: const InputDecoration(
                  labelText: 'Set Account Password',
                  hintText: 'Minimum 8 characters',
                ),
                validator: (v) =>
                    (v == null || v.length < 8) ? 'Minimum 8 characters required' : null,
              ),
            ],
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(null),
            child: const Text('Cancel'),
          ),
          ElevatedButton(
            onPressed: () {
              if (key.currentState?.validate() ?? false) {
                Navigator.of(ctx).pop(ctrl.text);
              }
            },
            child: const Text('Activate & Sign In'),
          ),
        ],
      ),
    );
    ctrl.dispose();
    return pwd;
  }

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;

    return Scaffold(
      backgroundColor:
          isDark ? AppColors.darkBackground : AppColors.lightBackground,
      body: SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 20),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              // Brand Header Card
              Container(
                padding: const EdgeInsets.all(20),
                decoration: BoxDecoration(
                  gradient: const LinearGradient(
                    colors: [AppColors.primary, AppColors.primaryVibrant],
                    begin: Alignment.topLeft,
                    end: Alignment.bottomRight,
                  ),
                  borderRadius: BorderRadius.circular(22),
                  boxShadow: [
                    BoxShadow(
                      color: AppColors.primary.withValues(alpha: 0.22),
                      blurRadius: 18,
                      offset: const Offset(0, 8),
                    ),
                  ],
                ),
                child: Row(
                  children: [
                    Container(
                      padding: const EdgeInsets.all(12),
                      decoration: BoxDecoration(
                        color: Colors.white.withValues(alpha: 0.16),
                        borderRadius: BorderRadius.circular(14),
                      ),
                      child: const Icon(
                        Icons.local_shipping_rounded,
                        color: Colors.white,
                        size: 28,
                      ),
                    ),
                    const SizedBox(width: 14),
                    const Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            'THE VAHAN',
                            style: TextStyle(
                              color: Colors.white,
                              fontWeight: FontWeight.w800,
                              fontSize: 20,
                              letterSpacing: 0.8,
                            ),
                          ),
                          SizedBox(height: 2),
                          Text(
                            'Owner Mobile Command Center',
                            style: TextStyle(
                              color: Colors.white70,
                              fontSize: 13,
                              fontWeight: FontWeight.w500,
                            ),
                          ),
                        ],
                      ),
                    ),
                  ],
                ),
              ),
              const SizedBox(height: 20),

              // Mode Selector
              Container(
                padding: const EdgeInsets.all(4),
                decoration: BoxDecoration(
                  color: isDark
                      ? AppColors.darkCardBackground
                      : AppColors.lightSurface,
                  borderRadius: BorderRadius.circular(14),
                  border: Border.all(
                    color: isDark ? AppColors.darkBorder : AppColors.lightBorder,
                  ),
                ),
                child: Row(
                  children: [
                    _modeButton(_AuthMode.password, 'Password', Icons.lock_outline),
                    _modeButton(_AuthMode.otp, 'Mobile OTP', Icons.sms_outlined),
                    _modeButton(_AuthMode.qr, 'QR Pairing', Icons.qr_code_scanner),
                  ],
                ),
              ),
              const SizedBox(height: 16),

              // Global Error / Info Banner (ALWAYS visible across all auth modes!)
              if (_error != null) ...[
                Container(
                  padding: const EdgeInsets.all(12),
                  decoration: BoxDecoration(
                    color: AppColors.error.withValues(alpha: 0.08),
                    borderRadius: BorderRadius.circular(12),
                    border: Border.all(
                      color: AppColors.error.withValues(alpha: 0.35),
                    ),
                  ),
                  child: Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const Icon(
                        Icons.error_outline_rounded,
                        color: AppColors.error,
                        size: 18,
                      ),
                      const SizedBox(width: 8),
                      Expanded(
                        child: Text(
                          _error!,
                          style: const TextStyle(
                            color: AppColors.error,
                            fontSize: 13,
                            fontWeight: FontWeight.w600,
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
                const SizedBox(height: 14),
              ],
              if (_infoMessage != null) ...[
                Container(
                  padding: const EdgeInsets.all(12),
                  decoration: BoxDecoration(
                    color: AppColors.success.withValues(alpha: 0.08),
                    borderRadius: BorderRadius.circular(12),
                    border: Border.all(
                      color: AppColors.success.withValues(alpha: 0.3),
                    ),
                  ),
                  child: Row(
                    children: [
                      const Icon(
                        Icons.check_circle_outline,
                        color: AppColors.success,
                        size: 18,
                      ),
                      const SizedBox(width: 8),
                      Expanded(
                        child: Text(
                          _infoMessage!,
                          style: const TextStyle(
                            color: AppColors.success,
                            fontSize: 13,
                            fontWeight: FontWeight.w600,
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
                const SizedBox(height: 14),
              ],

              // Active Auth Card
              Container(
                padding: const EdgeInsets.all(20),
                decoration: BoxDecoration(
                  color: isDark
                      ? AppColors.darkCardBackground
                      : AppColors.lightSurface,
                  borderRadius: BorderRadius.circular(20),
                  border: Border.all(
                    color: isDark ? AppColors.darkBorder : AppColors.lightBorder,
                  ),
                ),
                child: _buildModeContent(),
              ),
              const SizedBox(height: 18),
              Text(
                'Note: Driver credentials must sign in via the THE VAHAN Driver App.',
                textAlign: TextAlign.center,
                style: Theme.of(context).textTheme.bodySmall,
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _modeButton(_AuthMode mode, String label, IconData icon) {
    final active = _mode == mode;
    return Expanded(
      child: InkWell(
        onTap: () => setState(() {
          _mode = mode;
          _error = null;
          _infoMessage = null;
        }),
        borderRadius: BorderRadius.circular(10),
        child: Container(
          padding: const EdgeInsets.symmetric(vertical: 10),
          decoration: BoxDecoration(
            color: active ? AppColors.primary : Colors.transparent,
            borderRadius: BorderRadius.circular(10),
          ),
          child: Row(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              Icon(
                icon,
                size: 16,
                color: active ? Colors.white : AppColors.coolGray,
              ),
              const SizedBox(width: 5),
              Flexible(
                child: Text(
                  label,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(
                    fontSize: 12,
                    fontWeight: FontWeight.w700,
                    color: active ? Colors.white : AppColors.coolGray,
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _buildModeContent() {
    switch (_mode) {
      case _AuthMode.password:
        return Form(
          key: _formKey,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(
                'Sign in with Company Credentials',
                style: Theme.of(context).textTheme.titleLarge,
              ),
              const SizedBox(height: 4),
              Text(
                'Authorized owners, fleet managers, dispatchers & finance staff.',
                style: Theme.of(context).textTheme.bodySmall,
              ),
              const SizedBox(height: 18),
              TextFormField(
                controller: _loginIdController,
                keyboardType: TextInputType.emailAddress,
                decoration: const InputDecoration(
                  labelText: 'Email or Mobile Number',
                  hintText: 'owner@company.com or +91...',
                  prefixIcon: Icon(Icons.person_outline_rounded),
                ),
                validator: (v) =>
                    (v == null || v.trim().isEmpty) ? 'Enter email or phone' : null,
              ),
              const SizedBox(height: 14),
              TextFormField(
                controller: _passwordController,
                obscureText: _obscurePassword,
                decoration: InputDecoration(
                  labelText: 'Password',
                  prefixIcon: const Icon(Icons.lock_outline_rounded),
                  suffixIcon: IconButton(
                    icon: Icon(
                      _obscurePassword
                          ? Icons.visibility_outlined
                          : Icons.visibility_off_outlined,
                    ),
                    onPressed: () =>
                        setState(() => _obscurePassword = !_obscurePassword),
                  ),
                ),
                validator: (v) =>
                    (v == null || v.isEmpty) ? 'Enter your password' : null,
              ),
              const SizedBox(height: 20),
              ElevatedButton(
                onPressed: _isLoading ? null : _loginWithPassword,
                child: _isLoading
                    ? const SizedBox(
                        width: 22,
                        height: 22,
                        child: CircularProgressIndicator(
                          strokeWidth: 2.5,
                          color: Colors.white,
                        ),
                      )
                    : const Text('Sign In to Owner App'),
              ),
            ],
          ),
        );

      case _AuthMode.otp:
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              'Sign in via Mobile / Email OTP',
              style: Theme.of(context).textTheme.titleLarge,
            ),
            const SizedBox(height: 4),
            Text(
              'Instant MSG91 verification for your registered owner/staff number.',
              style: Theme.of(context).textTheme.bodySmall,
            ),
            const SizedBox(height: 18),
            TextField(
              controller: _otpIdController,
              enabled: !_otpSent,
              decoration: const InputDecoration(
                labelText: 'Mobile Number or Email',
                hintText: '+919876543210 or owner@company.com',
                prefixIcon: Icon(Icons.phone_android_rounded),
              ),
            ),
            if (_otpSent) ...[
              const SizedBox(height: 14),
              TextField(
                controller: _otpController,
                keyboardType: TextInputType.number,
                maxLength: 6,
                decoration: const InputDecoration(
                  labelText: 'Verification OTP',
                  hintText: 'Enter OTP digits',
                  prefixIcon: Icon(Icons.verified_user_outlined),
                ),
              ),
            ],
            const SizedBox(height: 18),
            ElevatedButton(
              onPressed: _isLoading ? null : (_otpSent ? _verifyOtp : _requestOtp),
              child: _isLoading
                  ? const SizedBox(
                      width: 22,
                      height: 22,
                      child: CircularProgressIndicator(
                        strokeWidth: 2.5,
                        color: Colors.white,
                      ),
                    )
                  : Text(_otpSent ? 'Verify OTP & Sign In' : 'Send OTP'),
            ),
            if (_otpSent) ...[
              const SizedBox(height: 10),
              Row(
                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                children: [
                  TextButton(
                    onPressed: _isLoading
                        ? null
                        : () => setState(() {
                              _otpSent = false;
                              _reqId = null;
                              _otpController.clear();
                              _error = null;
                            }),
                    child: const Text('Change Number'),
                  ),
                  TextButton(
                    onPressed: (_countdown > 0 || _isLoading) ? null : _resendOtp,
                    child: Text(
                      _countdown > 0 ? 'Resend in ${_countdown}s' : 'Resend OTP',
                    ),
                  ),
                ],
              ),
            ],
          ],
        );

      case _AuthMode.qr:
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              'Scan Web Dashboard / Invite QR',
              style: Theme.of(context).textTheme.titleLarge,
            ),
            const SizedBox(height: 4),
            Text(
              'Open THE VAHAN Web Dashboard -> Profile / Team Invite to display your pairing QR.',
              style: Theme.of(context).textTheme.bodySmall,
            ),
            const SizedBox(height: 14),
            ClipRRect(
              borderRadius: BorderRadius.circular(16),
              child: SizedBox(
                height: 230,
                child: Stack(
                  fit: StackFit.expand,
                  children: [
                    MobileScanner(
                      controller: _scannerController,
                      onDetect: (capture) {
                        for (final barcode in capture.barcodes) {
                          final val = barcode.rawValue;
                          if (val != null && val.isNotEmpty) {
                            _loginWithQrToken(val);
                            break;
                          }
                        }
                      },
                    ),
                    if (_isLoading)
                      Container(
                        color: Colors.black54,
                        child: const Center(
                          child: CircularProgressIndicator(color: Colors.white),
                        ),
                      ),
                  ],
                ),
              ),
            ),
            const SizedBox(height: 14),
            Row(
              children: [
                Expanded(
                  child: TextField(
                    controller: _manualQrController,
                    decoration: const InputDecoration(
                      labelText: 'Or paste Pairing Token',
                      hintText: 'Paste token if camera unavailable',
                      isDense: true,
                    ),
                  ),
                ),
                const SizedBox(width: 8),
                ElevatedButton(
                  onPressed: _isLoading
                      ? null
                      : () => _loginWithQrToken(_manualQrController.text),
                  child: const Text('Pair'),
                ),
              ],
            ),
          ],
        );
    }
  }
}
