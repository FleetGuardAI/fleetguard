import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:google_fonts/google_fonts.dart';

/// SC1 Driver — Anodized Graphite & Warm Paper v2 Design System tokens.
class SC1Colors {
  SC1Colors._();

  // Core surfaces
  static const Color graphite = Color(0xFF1C1F22);
  static const Color graphiteSurface = Color(0xFF2A2E33);
  static const Color graphiteBorder = Color(0xFF3D4248);

  static const Color warmPaper = Color(0xFFF5F4F0);
  static const Color cardSurface = Color(0xFFFFFFFF);
  static const Color cardBorder = Color(0xFFE6E4DD);

  static const Color warmStone = Color(0xFFF2F0EA);
  static const Color warmStoneBorder = Color(0xFFDCD9D0);
  static const Color plateBorder = Color(0xFFD4D2CA);

  // Accents & semantic
  static const Color amberPlate = Color(0xFFD9A11B);
  static const Color ownerBannerBg = Color(0xFFF5EFE0);
  static const Color ownerBannerBorder = Color(0xFFE5D8B8);
  static const Color ownerBannerIcon = Color(0xFFB58314);

  static const Color sosFill = Color(0xFF5B2326);
  static const Color sosBorder = Color(0xFF8C363B);
  static const Color helpPhoneRed = Color(0xFF9E3A3E);

  static const Color liveGreen = Color(0xFF1F7A4C);
  static const Color pausedAmber = Color(0xFFB45309);

  // Text & chrome
  static const Color textPrimary = Color(0xFF1C1F22);
  static const Color textMuted = Color(0xFF6E6D68);
  static const Color textBody = Color(0xFF4A4945);
  static const Color textMutedOnDark = Color(0xFFA8A6A0);
  static const Color textInactiveNav = Color(0xFF8C8A84);

  static const Color divider = Color(0xFFECEAE4);
  static const Color navBorder = Color(0xFFE5E3DC);

  // Elevation
  static const List<BoxShadow> cardShadow = [
    BoxShadow(
      color: Color(0x0D000000),
      blurRadius: 10,
      offset: Offset(0, 3),
    ),
  ];
}

class SC1Typography {
  SC1Typography._();

  static const List<String> _uiFallback = [
    'Noto Sans Devanagari',
    'Inter',
    'sans-serif',
  ];

  static const List<String> _monoFallback = [
    'monospace',
  ];

  static TextStyle ui({
    double fontSize = 14,
    FontWeight fontWeight = FontWeight.w400,
    Color color = SC1Colors.textPrimary,
    double? height,
    double? letterSpacing,
  }) {
    return GoogleFonts.plusJakartaSans(
      fontSize: fontSize,
      fontWeight: fontWeight,
      color: color,
      height: height,
      letterSpacing: letterSpacing,
    ).copyWith(fontFamilyFallback: _uiFallback);
  }

  static TextStyle mono({
    double fontSize = 14,
    FontWeight fontWeight = FontWeight.w700,
    Color color = SC1Colors.textPrimary,
    double? height,
    double? letterSpacing,
  }) {
    return GoogleFonts.ibmPlexMono(
      fontSize: fontSize,
      fontWeight: fontWeight,
      color: color,
      height: height,
      letterSpacing: letterSpacing,
      fontFeatures: const [FontFeature.tabularFigures()],
    ).copyWith(fontFamilyFallback: _monoFallback);
  }
}

class SC1Theme {
  SC1Theme._();

  static const SystemUiOverlayStyle darkHeaderOverlay = SystemUiOverlayStyle(
    statusBarColor: Colors.transparent,
    statusBarIconBrightness: Brightness.light,
    statusBarBrightness: Brightness.dark,
  );

  static BoxDecoration get cardDecoration => BoxDecoration(
        color: SC1Colors.cardSurface,
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: SC1Colors.cardBorder, width: 1),
        boxShadow: SC1Colors.cardShadow,
      );

  static BoxDecoration get secondaryButtonDecoration => BoxDecoration(
        color: SC1Colors.warmStone,
        borderRadius: BorderRadius.circular(10),
        border: Border.all(color: SC1Colors.warmStoneBorder, width: 1),
      );
}

/// Formats an integer using Indian digit grouping (e.g., `142390` -> `1,42,390`).
String formatIndianNumber(num value) {
  final isNegative = value < 0;
  final digits = value.abs().round().toString();
  if (digits.length <= 3) {
    return isNegative ? '-$digits' : digits;
  }

  final lastThree = digits.substring(digits.length - 3);
  final remaining = digits.substring(0, digits.length - 3);
  final buffer = StringBuffer();

  for (int i = 0; i < remaining.length; i++) {
    final posFromRight = remaining.length - i;
    buffer.write(remaining[i]);
    if (posFromRight > 1 && posFromRight % 2 == 1) {
      buffer.write(',');
    }
  }

  final formatted = '${buffer.toString()},$lastThree';
  return isNegative ? '-$formatted' : formatted;
}

/// Formats Indian vehicle plates nicely (`UP12AZ2390` -> `UP 12 AZ 2390`).
String formatIndianPlate(String raw) {
  final cleaned = raw.trim().toUpperCase();
  if (cleaned.isEmpty) return '--';
  if (cleaned.contains(' ')) return cleaned;
  final match = RegExp(r'^([A-Z]{2})(\d{1,2})([A-Z]{1,3})(\d{1,4})$')
      .firstMatch(cleaned.replaceAll('-', ''));
  if (match != null) {
    return '${match.group(1)} ${match.group(2)} ${match.group(3)} ${match.group(4)}';
  }
  return cleaned;
}

/// Shortens full geocoded addresses to concise city/place names (`Delhi, India` -> `Delhi`).
String shortenPlaceName(String? raw, String fallback) {
  if (raw == null || raw.trim().isEmpty) return fallback;
  final firstSegment = raw.split(',').first.trim();
  return firstSegment.isNotEmpty ? firstSegment : fallback;
}

/// Extracts a concise first name from a full name string.
String extractFirstName(String? fullName, {String fallback = 'Driver'}) {
  if (fullName == null || fullName.trim().isEmpty) return fallback;
  return fullName.trim().split(RegExp(r'\s+')).first;
}
