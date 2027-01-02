import 'package:flutter/material.dart';

/// Global SC1 Driver color tokens — Anodized Graphite & Warm Paper v2.
class AppColors {
  AppColors._();

  // --- Primary Brand (Matte Graphite & Warm Paper v2) ---
  static const Color primary = Color(0xFF1C1F22); // Matte Graphite
  static const Color primaryLight = Color(0xFF2A2E33);
  static const Color primaryDark = Color(0xFF1C1F22);
  static const Color forestGreen = Color(0xFF1F7A4C); // Restrained live status

  // --- Supporting Warm Neutrals ---
  static const Color mutedGreen = Color(0xFFF2F0EA); // Warm Stone
  static const Color emeraldSoft = Color(0xFFE8F3EC); // Soft Valid tint
  static const Color mintBorder = Color(0xFFDCD9D0); // Warm Stone border
  static const Color surfaceTint = Color(0xFFF5F4F0); // Warm Paper
  static const Color deepGraphite = Color(0xFF1C1F22);
  static const Color ink = Color(0xFF1C1F22);
  static const Color coolGray = Color(0xFF6E6D68);
  static const Color slate = Color(0xFF4A4945);
  static const Color blueGray = Color(0xFF6E6D68);

  // --- Accent & Industrial Status Colors ---
  static const Color amberAccent = Color(0xFFD9A11B);
  static const Color success = Color(0xFF1F7A4C); // Valid / Active / Closed
  static const Color warning = Color(0xFF9A6B0A); // Missing / Warning / Pending
  static const Color error = Color(0xFF8C2D32); // Error / Breakdown / SOS
  static const Color info = Color(0xFF2B4C7E); // Muted Ink Blue

  // Soft status pill surfaces
  static const Color successBg = Color(0xFFE8F3EC);
  static const Color warningBg = Color(0xFFF5EFE0);
  static const Color warningBorder = Color(0xFFE5D8B8);
  static const Color errorBg = Color(0xFFF9ECEC);
  static const Color sosFill = Color(0xFF5B2326);
  static const Color sosBorder = Color(0xFF8C363B);

  // Status mappings
  static const Color statusGreen = Color(0xFF1F7A4C);
  static const Color statusAmber = Color(0xFF9A6B0A);
  static const Color statusRed = Color(0xFF8C2D32);
  static const Color statusBlue = Color(0xFF2B4C7E);

  // Duty Status Colors
  static const Color onDuty = Color(0xFF1F7A4C);
  static const Color onBreak = Color(0xFF9A6B0A);
  static const Color offDuty = Color(0xFF6E6D68);

  static Color driverScoreColor(int score) {
    if (score >= 90) return success;
    if (score >= 70) return warning;
    return error;
  }

  // --- Matte Surface Tokens (NO glossy green gradients) ---
  static const LinearGradient primaryGradient = LinearGradient(
    colors: [Color(0xFF1C1F22), Color(0xFF1C1F22)],
    begin: Alignment.topLeft,
    end: Alignment.bottomRight,
  );

  static const LinearGradient softGreenGradient = LinearGradient(
    colors: [Color(0xFFF5F4F0), Color(0xFFF2F0EA)],
    begin: Alignment.topCenter,
    end: Alignment.bottomCenter,
  );

  static const LinearGradient heroCardGradient = LinearGradient(
    colors: [Color(0xFF1C1F22), Color(0xFF1C1F22)],
    begin: Alignment.topLeft,
    end: Alignment.bottomRight,
  );

  static const LinearGradient dangerGradient = LinearGradient(
    colors: [Color(0xFF5B2326), Color(0xFF8C363B)],
    begin: Alignment.topLeft,
    end: Alignment.bottomRight,
  );

  static Color glassSurface = Colors.white;
  static Color glassGreenSurface = const Color(0xFFF2F0EA);
  static Color glassBorder = const Color(0xFFE6E4DD);

  // --- Light Theme (Warm Paper Canvas) ---
  static const Color lightBackground = Color(0xFFF5F4F0);
  static const Color lightSurface = Color(0xFFFFFFFF);
  static const Color lightCardBackground = Color(0xFFFFFFFF);
  static const Color lightOnSurface = Color(0xFF1C1F22);
  static const Color lightOnSurfaceVariant = Color(0xFF6E6D68);
  static Color lightBorder = const Color(0xFFE6E4DD);
  static Color lightInputFill = const Color(0xFFFFFFFF);

  static List<BoxShadow> get cardShadow => const [
        BoxShadow(
          color: Color(0x0D000000),
          blurRadius: 10,
          offset: Offset(0, 3),
        ),
      ];
}
