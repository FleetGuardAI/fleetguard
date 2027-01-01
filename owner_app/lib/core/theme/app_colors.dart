import 'package:flutter/material.dart';

/// THE VAHAN Owner App Design System Palette — Monochrome Graphite & Warm Paper
class AppColors {
  AppColors._();

  // --- Brand Identity (Monochrome Dark-Charcoal / Zinc-900) ---
  static const Color primary = Color(0xFF1C1F22); // Anodized Graphite
  static const Color primaryVibrant = Color(0xFF27272A); // zinc-800
  static const Color primaryLight = Color(0xFF3F3F46); // zinc-700
  static const Color primaryDark = Color(0xFF121417);
  static const Color mutedGreen = Color(0xFFECEAE4); // warm stone recessed track
  static const Color softGreenTint = Color(0xFFF5F4F0); // warm paper surface

  // --- Typography Neutrals ---
  static const Color deepGraphite = Color(0xFF18181B); // zinc-900
  static const Color charcoalMuted = Color(0xFF3F3F46); // zinc-700
  static const Color coolGray = Color(0xFF71717A); // zinc-500
  static const Color blueGray = Color(0xFF52525B); // zinc-600

  // --- Semantic Status Colors (strictly for alerts, leaks & deltas) ---
  static const Color success = Color(0xFF166534); // pine green (deltas/moving only)
  static const Color warning = Color(0xFFB45309); // muted amber
  static const Color error = Color(0xFFB91C1C); // crimson leaks
  static const Color info = Color(0xFF2B4C7E); // muted ink blue

  static const Color softErrorBg = Color(0xFFFEF2F2);
  static const Color softWarningBg = Color(0xFFFFFBEB);
  static const Color softNeutralBg = Color(0xFFF4F4F5);

  static const Color statusGreen = success;
  static const Color statusAmber = warning;
  static const Color statusRed = error;
  static const Color statusBlue = info;

  // --- Warm Paper Light Surface System ---
  static const Color lightBackground = Color(0xFFF5F4F0); // Warm Paper
  static const Color lightSurface = Color(0xFFFFFFFF);
  static const Color lightCardBackground = Color(0xFFFFFFFF);
  static const Color lightOnSurface = deepGraphite;
  static const Color lightOnSurfaceVariant = coolGray;
  static const Color lightBorder = Color(0xFFE7E5E0); // warm hairline border
  static const Color lightInputFill = Color(0xFFECEAE4); // warm stone recessed track

  // --- Dark Theme Surface System ---
  static const Color darkBackground = Color(0xFF09090B);
  static const Color darkSurface = Color(0xFF18181B);
  static const Color darkCardBackground = Color(0xFF27272A);
  static const Color darkOnSurface = Color(0xFFFAFAF9);
  static const Color darkOnSurfaceVariant = Color(0xFFA1A1AA);
  static const Color darkBorder = Color(0xFF3F3F46);
  static const Color darkInputFill = Color(0xFF18181B);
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
  static const double sm = 8;
  static const double md = 12;
  static const double lg = 16;
  static const double xl = 24;
}
