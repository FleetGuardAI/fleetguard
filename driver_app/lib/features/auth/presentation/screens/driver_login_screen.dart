import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../../l10n/driver_strings.dart';
import '../../../../theme/sc1_theme.dart';

class DriverLoginScreen extends ConsumerWidget {
  const DriverLoginScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final locale = ref.watch(driverLocaleProvider);
    final isHi = locale == DriverLocale.hi;

    return AnnotatedRegion<SystemUiOverlayStyle>(
      value: SC1Theme.darkHeaderOverlay,
      child: Scaffold(
        backgroundColor: SC1Colors.warmPaper,
        body: SingleChildScrollView(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              // Matte Graphite Header Block
              Container(
                color: SC1Colors.graphite,
                padding: EdgeInsets.fromLTRB(
                  20,
                  MediaQuery.paddingOf(context).top + 20,
                  20,
                  32,
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                      children: [
                        Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            Container(
                              width: 40,
                              height: 40,
                              decoration: BoxDecoration(
                                color: SC1Colors.graphiteSurface,
                                borderRadius: BorderRadius.circular(10),
                                border: Border.all(color: SC1Colors.graphiteBorder),
                              ),
                              child: const Icon(
                                Icons.local_shipping_rounded,
                                size: 22,
                                color: SC1Colors.amberPlate,
                              ),
                            ),
                            const SizedBox(width: 10),
                            Text(
                              'SC1 Driver',
                              style: SC1Typography.ui(
                                fontSize: 20,
                                fontWeight: FontWeight.w700,
                                color: Colors.white,
                              ),
                            ),
                          ],
                        ),
                        _LoginLangToggle(
                          locale: locale,
                          onChanged: (next) {
                            ref.read(driverLocaleProvider.notifier).setLocale(next);
                          },
                        ),
                      ],
                    ),
                    const SizedBox(height: 20),
                    Container(
                      padding: const EdgeInsets.symmetric(
                        horizontal: 9,
                        vertical: 4,
                      ),
                      decoration: BoxDecoration(
                        color: SC1Colors.graphiteSurface,
                        borderRadius: BorderRadius.circular(5),
                        border: Border.all(color: SC1Colors.graphiteBorder),
                      ),
                      child: Text(
                        isHi ? 'ड्राइवर पार्टनर' : 'DRIVER PARTNER',
                        style: SC1Typography.ui(
                          fontSize: 10,
                          fontWeight: FontWeight.w700,
                          color: SC1Colors.textMutedOnDark,
                          letterSpacing: 0.9,
                        ),
                      ),
                    ),
                    const SizedBox(height: 12),
                    Text(
                      isHi
                          ? 'नमस्ते, अपने ट्रक से जुड़ें'
                          : 'Sign in to your truck',
                      style: SC1Typography.ui(
                        fontSize: 24,
                        fontWeight: FontWeight.w700,
                        color: Colors.white,
                        height: 1.2,
                      ),
                    ),
                    const SizedBox(height: 6),
                    Text(
                      isHi
                          ? 'QR कोड स्कैन करें या मोबाइल नंबर OTP से लॉगिन करें।'
                          : 'Scan your fleet QR code or sign in securely with mobile OTP.',
                      style: SC1Typography.ui(
                        fontSize: 13.5,
                        color: SC1Colors.textMutedOnDark,
                        height: 1.35,
                      ),
                    ),
                  ],
                ),
              ),

              Padding(
                padding: const EdgeInsets.fromLTRB(20, 22, 20, 28),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    // Primary CTA: Join a Fleet
                    SizedBox(
                      height: 52,
                      child: ElevatedButton.icon(
                        key: const Key('driver_join_fleet_button'),
                        onPressed: () => context.push('/auth/qr-scan'),
                        style: ElevatedButton.styleFrom(
                          backgroundColor: SC1Colors.graphite,
                          foregroundColor: Colors.white,
                          elevation: 0,
                          shape: RoundedRectangleBorder(
                            borderRadius: BorderRadius.circular(10),
                          ),
                        ),
                        icon: const Icon(Icons.group_add_rounded, size: 20),
                        label: Text(
                          isHi
                              ? 'फ्लीट से जुड़ें (QR / कोड)'
                              : 'Join a Fleet',
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: SC1Typography.ui(
                            fontSize: 15,
                            fontWeight: FontWeight.w600,
                            color: Colors.white,
                          ),
                        ),
                      ),
                    ),

                    const SizedBox(height: 18),

                    // Option 1: QR Code Card
                    _buildLoginCard(
                      icon: Icons.qr_code_scanner_rounded,
                      iconBg: SC1Colors.graphite,
                      iconColor: SC1Colors.amberPlate,
                      title: isHi ? 'QR कोड से लॉगिन' : 'Login with QR Code',
                      subtitle: isHi
                          ? 'अपना फ्लीट QR स्कैन करें या 8-अक्षर का WhatsApp इनवाइट कोड डालें'
                          : 'Scan the official QR code or enter your 8-char WhatsApp invite code',
                      badgeText: isHi ? 'सुझाया गया' : 'RECOMMENDED',
                      continueLabel: isHi ? 'आगे बढ़ें' : 'Continue',
                      onTap: () => context.push('/auth/qr-scan'),
                    ),

                    const SizedBox(height: 14),

                    // Option 2: Mobile Number OTP Card
                    _buildLoginCard(
                      icon: Icons.phone_android_rounded,
                      iconBg: SC1Colors.warmStone,
                      iconColor: SC1Colors.graphite,
                      title: isHi
                          ? 'मोबाइल नंबर से लॉगिन'
                          : 'Login with Mobile Number',
                      subtitle: isHi
                          ? 'सुरक्षित OTP वेरिफिकेशन से अपना अकाउंट खोलें'
                          : 'Access your account or switch fleets using secure OTP verification',
                      badgeText: null,
                      continueLabel: isHi ? 'आगे बढ़ें' : 'Continue',
                      onTap: () => context.push('/auth/phone-verify'),
                    ),

                    const SizedBox(height: 32),

                    Container(
                      padding: const EdgeInsets.symmetric(
                        horizontal: 14,
                        vertical: 12,
                      ),
                      decoration: BoxDecoration(
                        color: SC1Colors.cardSurface,
                        borderRadius: BorderRadius.circular(12),
                        border: Border.all(color: SC1Colors.cardBorder),
                      ),
                      child: Row(
                        mainAxisAlignment: MainAxisAlignment.center,
                        children: [
                          const Icon(
                            Icons.verified_user_outlined,
                            size: 17,
                            color: SC1Colors.graphite,
                          ),
                          const SizedBox(width: 8),
                          Flexible(
                            child: Text(
                              isHi
                                  ? 'सुरक्षित मल्टी-फ्लीट • SC1 Driver नेटवर्क'
                                  : 'Multi-Fleet Security • Official SC1 Driver Network',
                              style: SC1Typography.ui(
                                fontSize: 12,
                                fontWeight: FontWeight.w500,
                                color: SC1Colors.textMuted,
                              ),
                              textAlign: TextAlign.center,
                            ),
                          ),
                        ],
                      ),
                    ),
                  ],
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _buildLoginCard({
    required IconData icon,
    required Color iconBg,
    required Color iconColor,
    required String title,
    required String subtitle,
    required String? badgeText,
    required String continueLabel,
    required VoidCallback onTap,
  }) {
    return Material(
      color: Colors.transparent,
      child: InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(16),
        child: Container(
          padding: const EdgeInsets.all(16),
          decoration: SC1Theme.cardDecoration,
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Container(
                width: 48,
                height: 48,
                decoration: BoxDecoration(
                  color: iconBg,
                  borderRadius: BorderRadius.circular(12),
                ),
                child: Icon(icon, size: 24, color: iconColor),
              ),
              const SizedBox(width: 14),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        Expanded(
                          child: Text(
                            title,
                            style: SC1Typography.ui(
                              fontSize: 15.5,
                              fontWeight: FontWeight.w700,
                              color: SC1Colors.textPrimary,
                            ),
                          ),
                        ),
                        if (badgeText != null)
                          Container(
                            padding: const EdgeInsets.symmetric(
                              horizontal: 7,
                              vertical: 3,
                            ),
                            decoration: BoxDecoration(
                              color: SC1Colors.ownerBannerBg,
                              borderRadius: BorderRadius.circular(5),
                              border: Border.all(
                                color: SC1Colors.ownerBannerBorder,
                              ),
                            ),
                            child: Text(
                              badgeText,
                              style: SC1Typography.ui(
                                fontSize: 9.5,
                                fontWeight: FontWeight.w700,
                                color: const Color(0xFF9A6B0A),
                              ),
                            ),
                          ),
                      ],
                    ),
                    const SizedBox(height: 5),
                    Text(
                      subtitle,
                      style: SC1Typography.ui(
                        fontSize: 12.5,
                        color: SC1Colors.textMuted,
                        height: 1.35,
                      ),
                    ),
                    const SizedBox(height: 10),
                    Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Text(
                          continueLabel,
                          style: SC1Typography.ui(
                            fontSize: 12.5,
                            fontWeight: FontWeight.w700,
                            color: SC1Colors.graphite,
                          ),
                        ),
                        const SizedBox(width: 4),
                        const Icon(
                          Icons.arrow_forward_rounded,
                          size: 15,
                          color: SC1Colors.graphite,
                        ),
                      ],
                    ),
                  ],
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _LoginLangToggle extends StatelessWidget {
  const _LoginLangToggle({required this.locale, required this.onChanged});

  final DriverLocale locale;
  final ValueChanged<DriverLocale> onChanged;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.all(3),
      decoration: BoxDecoration(
        color: SC1Colors.graphiteSurface,
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: SC1Colors.graphiteBorder),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          _seg('English', locale == DriverLocale.en, () => onChanged(DriverLocale.en)),
          _seg('हिन्दी', locale == DriverLocale.hi, () => onChanged(DriverLocale.hi)),
        ],
      ),
    );
  }

  Widget _seg(String label, bool active, VoidCallback onTap) {
    return InkWell(
      onTap: onTap,
      borderRadius: BorderRadius.circular(6),
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 5),
        decoration: BoxDecoration(
          color: active ? Colors.white : Colors.transparent,
          borderRadius: BorderRadius.circular(6),
        ),
        child: Text(
          label,
          style: SC1Typography.ui(
            fontSize: 11.5,
            fontWeight: active ? FontWeight.w700 : FontWeight.w500,
            color: active ? SC1Colors.textPrimary : SC1Colors.textMutedOnDark,
          ),
        ),
      ),
    );
  }
}
