import 'package:flutter/material.dart';

class AppColors {
  AppColors._();

  // --- THE VAHAN Primary Brand Colors (White + Deep Green) ---
  static const Color primary = Color(0xFF0F9D58); // Deep Emerald Green
  static const Color primaryLight = Color(0xFF34B26C);
  static const Color primaryDark = Color(0xFF087540);
  static const Color forestGreen = Color(0xFF065F46);

  // --- Supporting Greens & Neutrals ---
  static const Color mutedGreen = Color(0xFFE6F4EA);
  static const Color emeraldSoft = Color(0xFFD1FAE5);
  static const Color mintBorder = Color(0xFFA7F3D0);
  static const Color surfaceTint = Color(0xFFF3FAF6);
  static const Color deepGraphite = Color(0xFF1E2124);
  static const Color ink = Color(0xFF111827);
  static const Color coolGray = Color(0xFF6B7280);
  static const Color slate = Color(0xFF475569);
  static const Color blueGray = Color(0xFF546E7A);

  // --- Semantic & Status Colors ---
  static const Color success = Color(0xFF0F9D58);
  static const Color warning = Color(0xFFF59E0B); // Amber
  static const Color error = Color(0xFFDC2626); // Red
  static const Color info = Color(0xFF2563EB); // Blue

  // Status mappings
  static const Color statusGreen = Color(0xFF0F9D58); // healthy/active/completed
  static const Color statusAmber = Color(0xFFF59E0B); // warning/attention
  static const Color statusRed = Color(0xFFDC2626);   // critical/failed
  static const Color statusBlue = Color(0xFF2563EB);  // information/in-progress

  // Duty Status Colors
  static const Color onDuty = Color(0xFF0F9D58);
  static const Color onBreak = Color(0xFFF59E0B);
  static const Color offDuty = Color(0xFF6B7280);

  static Color driverScoreColor(int score) {
    if (score >= 90) return success;
    if (score >= 70) return warning;
    return error;
  }

  // --- Gradients & Glassmorphism Tokens ---
  static const LinearGradient primaryGradient = LinearGradient(
    colors: [Color(0xFF0F9D58), Color(0xFF087540)],
    begin: Alignment.topLeft,
    end: Alignment.bottomRight,
  );

  static const LinearGradient softGreenGradient = LinearGradient(
    colors: [Color(0xFFF7FCFA), Color(0xFFE8F7EE)],
    begin: Alignment.topCenter,
    end: Alignment.bottomCenter,
  );

  static const LinearGradient heroCardGradient = LinearGradient(
    colors: [Color(0xFF0B8449), Color(0xFF065F36)],
    begin: Alignment.topLeft,
    end: Alignment.bottomRight,
  );

  static const LinearGradient dangerGradient = LinearGradient(
    colors: [Color(0xFFEF4444), Color(0xFFB91C1C)],
    begin: Alignment.topLeft,
    end: Alignment.bottomRight,
  );

  static Color glassSurface = Colors.white.withValues(alpha: 0.88);
  static Color glassGreenSurface = const Color(0xFFE6F4EA).withValues(alpha: 0.82);
  static Color glassBorder = Colors.white.withValues(alpha: 0.72);

  // --- Light Theme ---
  static const Color lightBackground = Color(0xFFF6FAF7); // Crisp White / Soft Mint Tint
  static const Color lightSurface = Color(0xFFFFFFFF);
  static const Color lightCardBackground = Color(0xFFFFFFFF);
  static const Color lightOnSurface = Color(0xFF111827);
  static const Color lightOnSurfaceVariant = Color(0xFF6B7280);
  static Color lightBorder = const Color(0xFFE2ECE6);
  static Color lightInputFill = const Color(0xFFF8FBF9);

  static List<BoxShadow> get cardShadow => [
        BoxShadow(
          color: const Color(0xFF087540).withValues(alpha: 0.06),
          blurRadius: 16,
          offset: const Offset(0, 6),
        ),
      ];
}
