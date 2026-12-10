import 'package:flutter/material.dart';

/// THE VAHAN Owner App Design System Palette
class AppColors {
  AppColors._();

  // --- Brand Identity (Deep Forest Green + Fresh Green) ---
  static const Color primary = Color(0xFF0A5C36); // Deep forest green
  static const Color primaryVibrant = Color(0xFF0F9D58); // Brand emerald
  static const Color primaryLight = Color(0xFF10B981); // Fresh green
  static const Color primaryDark = Color(0xFF064025);
  static const Color mutedGreen = Color(0xFFE8F5EE);
  static const Color softGreenTint = Color(0xFFF2FAF6);

  // --- Typography Neutrals ---
  static const Color deepGraphite = Color(0xFF0F172A); // Dark charcoal
  static const Color charcoalMuted = Color(0xFF334155);
  static const Color coolGray = Color(0xFF64748B);
  static const Color blueGray = Color(0xFF475569);

  // --- Semantic Status Colors ---
  static const Color success = Color(0xFF0F9D58);
  static const Color warning = Color(0xFFD97706);
  static const Color error = Color(0xFFDC2626);
  static const Color info = Color(0xFF2563EB);

  static const Color statusGreen = success;
  static const Color statusAmber = warning;
  static const Color statusRed = error;
  static const Color statusBlue = info;

  // --- Clean Light Surface System ---
  static const Color lightBackground = Color(0xFFF6F9F7); // Soft off-white
  static const Color lightSurface = Color(0xFFFFFFFF); // Clean white
  static const Color lightCardBackground = Color(0xFFFFFFFF);
  static const Color lightOnSurface = deepGraphite;
  static const Color lightOnSurfaceVariant = coolGray;
  static const Color lightBorder = Color(0xFFE2EAE5);
  static const Color lightInputFill = Color(0xFFF8FAFC);

  // --- Dark Theme Surface System ---
  static const Color darkBackground = Color(0xFF0F1412);
  static const Color darkSurface = Color(0xFF171E1B);
  static const Color darkCardBackground = Color(0xFF1E2622);
  static const Color darkOnSurface = Color(0xFFF1F5F3);
  static const Color darkOnSurfaceVariant = Color(0xFF94A39B);
  static const Color darkBorder = Color(0xFF2A3530);
  static const Color darkInputFill = Color(0xFF1A221E);
}

class AppSpacing {
  AppSpacing._();
  static const double xs = 4;
  static const double sm = 8;
  static const double md = 12;
  static const double lg = 16;
  static const double xl = 24;
  static const double xxl = 32;
}

class AppRadii {
  AppRadii._();
  static const double sm = 10;
  static const double md = 14;
  static const double lg = 18;
  static const double xl = 24;
}
