import 'dart:async';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:mobile_scanner/mobile_scanner.dart';
import '../../../../core/network/api_client.dart';
import '../../../../core/services/auth_service.dart';

enum _AuthMode { password, otp, qr }

class LoginScreen extends ConsumerStatefulWidget {
  const LoginScreen({super.key});

  @override
  ConsumerState<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends ConsumerState<LoginScreen> {
  final MobileScannerController? _scannerController =
      kIsWeb ? null : MobileScannerController();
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
    _scannerController?.dispose();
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
        context.go('/today');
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
        context.go('/today');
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
          if (mounted) context.go('/today');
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
        context.go('/today');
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

  InputDecoration _inputDecoration({
    required String labelText,
    String? hintText,
    Widget? prefixIcon,
    Widget? suffixIcon,
  }) {
    return InputDecoration(
      labelText: labelText,
      hintText: hintText,
      prefixIcon: prefixIcon,
      suffixIcon: suffixIcon,
      filled: true,
      fillColor: Colors.white,
      labelStyle: const TextStyle(color: Color(0xFF52525B), fontSize: 13.5),
      hintStyle: const TextStyle(color: Color(0xFFA1A1AA), fontSize: 13.5),
      enabledBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(12),
        borderSide: const BorderSide(color: Color(0xFFD4D4D8)),
      ),
      focusedBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(12),
        borderSide: const BorderSide(color: Color(0xFF18181B), width: 1.6),
      ),
      errorBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(12),
        borderSide: const BorderSide(color: Color(0xFFB91C1C)),
      ),
      focusedErrorBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(12),
        borderSide: const BorderSide(color: Color(0xFFB91C1C), width: 1.6),
      ),
      contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 14),
    );
  }

  ButtonStyle get _primaryButtonStyle => ElevatedButton.styleFrom(
        backgroundColor: const Color(0xFF18181B),
        foregroundColor: Colors.white,
        disabledBackgroundColor: const Color(0xFF71717A),
        disabledForegroundColor: Colors.white70,
        elevation: 0,
        minimumSize: const Size(double.infinity, 48),
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(12),
        ),
        textStyle: const TextStyle(
          fontSize: 15,
          fontWeight: FontWeight.w700,
          letterSpacing: -0.1,
        ),
      );

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: const Color(0xFFFAFAF9),
      body: SafeArea(
        child: Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 460),
            child: SingleChildScrollView(
              padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 24),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  // Monochrome Dark Charcoal Brand Header Card
                  Container(
                    padding: const EdgeInsets.all(22),
                    decoration: BoxDecoration(
                      color: const Color(0xFF1C1F22),
                      gradient: const LinearGradient(
                        begin: Alignment.topCenter,
                        end: Alignment.bottomCenter,
                        colors: [
                          Color(0xFF23272B),
                          Color(0xFF1C1F22),
                        ],
                      ),
                      borderRadius: BorderRadius.circular(16),
                      boxShadow: [
                        BoxShadow(
                          color: Colors.black.withValues(alpha: 0.08),
                          blurRadius: 16,
                          offset: const Offset(0, 6),
                        ),
                      ],
                    ),
                    child: Row(
                      children: [
                        Container(
                          padding: const EdgeInsets.all(11),
                          decoration: BoxDecoration(
                            color: Colors.white.withValues(alpha: 0.1),
                            borderRadius: BorderRadius.circular(12),
                            border: Border.all(
                              color: Colors.white.withValues(alpha: 0.14),
                            ),
                          ),
                          child: const Icon(
                            Icons.local_shipping_rounded,
                            color: Color(0xFFFAFAF9),
                            size: 26,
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
                                  color: Color(0xFFFAFAF9),
                                  fontWeight: FontWeight.w800,
                                  fontSize: 19,
                                  letterSpacing: 0.6,
                                ),
                              ),
                              SizedBox(height: 3),
                              Text(
                                'Namaste · Sign in to your fleet',
                                style: TextStyle(
                                  color: Color(0xFFA1A1AA),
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
                  const SizedBox(height: 18),

                  // Neutral Segmented Tabs (matching Settings pill bar)
                  Container(
                    padding: const EdgeInsets.all(4),
                    decoration: BoxDecoration(
                      color: const Color(0xFFF4F4F5),
                      borderRadius: BorderRadius.circular(12),
                      border: Border.all(color: const Color(0xFFE4E4E7)),
                    ),
                    child: Row(
                      children: [
                        _modeButton(_AuthMode.password, 'Password', Icons.lock_outline_rounded),
                        _modeButton(_AuthMode.otp, 'Mobile OTP', Icons.sms_outlined),
                        _modeButton(_AuthMode.qr, 'QR Pairing', Icons.qr_code_scanner_rounded),
                      ],
                    ),
                  ),
                  const SizedBox(height: 16),

                  // Global Error / Info Banner
                  if (_error != null) ...[
                    Container(
                      padding: const EdgeInsets.all(12),
                      decoration: BoxDecoration(
                        color: const Color(0xFFFEF2F2),
                        borderRadius: BorderRadius.circular(12),
                        border: Border.all(
                          color: const Color(0xFFFECACA),
                        ),
                      ),
                      child: Row(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          const Icon(
                            Icons.error_outline_rounded,
                            color: Color(0xFFB91C1C),
                            size: 18,
                          ),
                          const SizedBox(width: 8),
                          Expanded(
                            child: Text(
                              _error!,
                              style: const TextStyle(
                                color: Color(0xFFB91C1C),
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
                        color: const Color(0xFFF4F4F5),
                        borderRadius: BorderRadius.circular(12),
                        border: Border.all(color: const Color(0xFFE4E4E7)),
                      ),
                      child: Row(
                        children: [
                          const Icon(
                            Icons.check_circle_outline_rounded,
                            color: Color(0xFF18181B),
                            size: 18,
                          ),
                          const SizedBox(width: 8),
                          Expanded(
                            child: Text(
                              _infoMessage!,
                              style: const TextStyle(
                                color: Color(0xFF18181B),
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

                  // Crisp White Login Form Card
                  Container(
                    padding: const EdgeInsets.all(22),
                    decoration: BoxDecoration(
                      color: Colors.white,
                      borderRadius: BorderRadius.circular(16),
                      border: Border.all(color: const Color(0xFFE4E4E7)),
                      boxShadow: [
                        BoxShadow(
                          color: Colors.black.withValues(alpha: 0.03),
                          blurRadius: 10,
                          offset: const Offset(0, 4),
                        ),
                      ],
                    ),
                    child: _buildModeContent(),
                  ),
                  const SizedBox(height: 16),
                  const Text(
                    'Driver accounts should sign in via the THE VAHAN Driver App.',
                    textAlign: TextAlign.center,
                    style: TextStyle(
                      color: Color(0xFF71717A),
                      fontSize: 12,
                    ),
                  ),
                ],
              ),
            ),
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
        borderRadius: BorderRadius.circular(9),
        child: AnimatedContainer(
          duration: const Duration(milliseconds: 160),
          padding: const EdgeInsets.symmetric(vertical: 10),
          decoration: BoxDecoration(
            color: active ? Colors.white : Colors.transparent,
            borderRadius: BorderRadius.circular(9),
            boxShadow: active
                ? [
                    BoxShadow(
                      color: Colors.black.withValues(alpha: 0.06),
                      blurRadius: 6,
                      offset: const Offset(0, 2),
                    ),
                  ]
                : null,
          ),
          child: Row(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              Icon(
                icon,
                size: 15,
                color: active ? const Color(0xFF18181B) : const Color(0xFF71717A),
              ),
              const SizedBox(width: 5),
              Flexible(
                child: Text(
                  label,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(
                    fontSize: 12,
                    fontWeight: active ? FontWeight.w700 : FontWeight.w500,
                    color: active ? const Color(0xFF18181B) : const Color(0xFF71717A),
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
              const Text(
                'Sign in with company credentials',
                style: TextStyle(
                  color: Color(0xFF18181B),
                  fontSize: 17,
                  fontWeight: FontWeight.w700,
                  letterSpacing: -0.2,
                ),
              ),
              const SizedBox(height: 4),
              const Text(
                'Authorized owners, fleet managers, dispatchers & finance staff.',
                style: TextStyle(
                  color: Color(0xFF71717A),
                  fontSize: 12.5,
                ),
              ),
              const SizedBox(height: 18),
              TextFormField(
                controller: _loginIdController,
                keyboardType: TextInputType.emailAddress,
                style: const TextStyle(color: Color(0xFF18181B)),
                decoration: _inputDecoration(
                  labelText: 'Email or Mobile Number',
                  hintText: 'owner@company.com or +91...',
                  prefixIcon: const Icon(Icons.person_outline_rounded, color: Color(0xFF71717A)),
                ),
                validator: (v) =>
                    (v == null || v.trim().isEmpty) ? 'Enter email or phone' : null,
              ),
              const SizedBox(height: 14),
              TextFormField(
                controller: _passwordController,
                obscureText: _obscurePassword,
                style: const TextStyle(color: Color(0xFF18181B)),
                decoration: _inputDecoration(
                  labelText: 'Password',
                  prefixIcon: const Icon(Icons.lock_outline_rounded, color: Color(0xFF71717A)),
                  suffixIcon: IconButton(
                    icon: Icon(
                      _obscurePassword
                          ? Icons.visibility_outlined
                          : Icons.visibility_off_outlined,
                      color: const Color(0xFF71717A),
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
                style: _primaryButtonStyle,
                onPressed: _isLoading ? null : _loginWithPassword,
                child: _isLoading
                    ? const SizedBox(
                        width: 20,
                        height: 20,
                        child: CircularProgressIndicator(
                          strokeWidth: 2.2,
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
            const Text(
              'Sign in via Mobile / Email OTP',
              style: TextStyle(
                color: Color(0xFF18181B),
                fontSize: 17,
                fontWeight: FontWeight.w700,
                letterSpacing: -0.2,
              ),
            ),
            const SizedBox(height: 4),
            const Text(
              'Instant verification for your registered owner or staff number.',
              style: TextStyle(
                color: Color(0xFF71717A),
                fontSize: 12.5,
              ),
            ),
            const SizedBox(height: 18),
            TextField(
              controller: _otpIdController,
              enabled: !_otpSent,
              style: const TextStyle(color: Color(0xFF18181B)),
              decoration: _inputDecoration(
                labelText: 'Mobile Number or Email',
                hintText: '+919876543210 or owner@company.com',
                prefixIcon: const Icon(Icons.phone_android_rounded, color: Color(0xFF71717A)),
              ),
            ),
            if (_otpSent) ...[
              const SizedBox(height: 14),
              TextField(
                controller: _otpController,
                keyboardType: TextInputType.number,
                maxLength: 6,
                style: const TextStyle(color: Color(0xFF18181B)),
                decoration: _inputDecoration(
                  labelText: 'Verification OTP',
                  hintText: 'Enter OTP digits',
                  prefixIcon: const Icon(Icons.verified_user_outlined, color: Color(0xFF71717A)),
                ),
              ),
            ],
            const SizedBox(height: 18),
            ElevatedButton(
              style: _primaryButtonStyle,
              onPressed: _isLoading ? null : (_otpSent ? _verifyOtp : _requestOtp),
              child: _isLoading
                  ? const SizedBox(
                      width: 20,
                      height: 20,
                      child: CircularProgressIndicator(
                        strokeWidth: 2.2,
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
                    child: const Text(
                      'Change Number',
                      style: TextStyle(color: Color(0xFF52525B)),
                    ),
                  ),
                  TextButton(
                    onPressed: (_countdown > 0 || _isLoading) ? null : _resendOtp,
                    child: Text(
                      _countdown > 0 ? 'Resend in ${_countdown}s' : 'Resend OTP',
                      style: const TextStyle(color: Color(0xFF18181B), fontWeight: FontWeight.w600),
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
            const Text(
              'Scan Web Dashboard / Invite QR',
              style: TextStyle(
                color: Color(0xFF18181B),
                fontSize: 17,
                fontWeight: FontWeight.w700,
                letterSpacing: -0.2,
              ),
            ),
            const SizedBox(height: 4),
            const Text(
              'Open THE VAHAN Web Dashboard → Profile / Team Invite to display your pairing QR.',
              style: TextStyle(
                color: Color(0xFF71717A),
                fontSize: 12.5,
              ),
            ),
            const SizedBox(height: 14),
            if (kIsWeb || _scannerController == null)
              Container(
                padding: const EdgeInsets.symmetric(vertical: 28, horizontal: 16),
                decoration: BoxDecoration(
                  color: const Color(0xFFF4F4F5),
                  borderRadius: BorderRadius.circular(12),
                  border: Border.all(color: const Color(0xFFE4E4E7)),
                ),
                child: const Column(
                  children: [
                    Icon(Icons.qr_code_2_rounded, size: 40, color: Color(0xFF52525B)),
                    SizedBox(height: 8),
                    Text(
                      'Camera QR scanning is available on the Android app.',
                      textAlign: TextAlign.center,
                      style: TextStyle(
                        color: Color(0xFF52525B),
                        fontSize: 12.5,
                        fontWeight: FontWeight.w500,
                      ),
                    ),
                    SizedBox(height: 4),
                    Text(
                      'Paste your pairing token below to test on Web.',
                      textAlign: TextAlign.center,
                      style: TextStyle(color: Color(0xFF71717A), fontSize: 12),
                    ),
                  ],
                ),
              )
            else
              ClipRRect(
                borderRadius: BorderRadius.circular(14),
                child: SizedBox(
                  height: 220,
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
                    style: const TextStyle(color: Color(0xFF18181B)),
                    decoration: _inputDecoration(
                      labelText: 'Or paste Pairing Token',
                      hintText: 'Paste token',
                    ),
                  ),
                ),
                const SizedBox(width: 8),
                SizedBox(
                  height: 48,
                  child: ElevatedButton(
                    style: ElevatedButton.styleFrom(
                      backgroundColor: const Color(0xFF18181B),
                      foregroundColor: Colors.white,
                      elevation: 0,
                      shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(12),
                      ),
                      padding: const EdgeInsets.symmetric(horizontal: 20),
                    ),
                    onPressed: _isLoading
                        ? null
                        : () => _loginWithQrToken(_manualQrController.text),
                    child: const Text('Pair', style: TextStyle(fontWeight: FontWeight.w700)),
                  ),
                ),
              ],
            ),
          ],
        );
    }
  }
}
