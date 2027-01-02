import 'package:flutter/material.dart';
import 'app_colors.dart';

class AppTheme {
  AppTheme._();

  static const String _fontFamily = 'Plus Jakarta Sans';
  static const List<String> _uiFallback = [
    'Noto Sans Devanagari',
    'Inter',
    'sans-serif',
  ];

  static TextTheme get _textTheme {
    TextStyle style(
      Color color, {
      FontWeight weight = FontWeight.w400,
    }) =>
        TextStyle(
          fontFamily: _fontFamily,
          fontFamilyFallback: _uiFallback,
          color: color,
          fontWeight: weight,
        );

    return TextTheme(
      displayLarge: style(AppColors.lightOnSurface, weight: FontWeight.w800),
      displayMedium: style(AppColors.lightOnSurface, weight: FontWeight.w700),
      displaySmall: style(AppColors.lightOnSurface, weight: FontWeight.w700),
      headlineLarge: style(AppColors.lightOnSurface, weight: FontWeight.w700),
      headlineMedium: style(AppColors.lightOnSurface, weight: FontWeight.w700),
      headlineSmall: style(AppColors.lightOnSurface, weight: FontWeight.w700),
      titleLarge: style(AppColors.lightOnSurface, weight: FontWeight.w600),
      titleMedium: style(AppColors.lightOnSurface, weight: FontWeight.w600),
      titleSmall: style(AppColors.lightOnSurface, weight: FontWeight.w600),
      bodyLarge: style(AppColors.lightOnSurface),
      bodyMedium: style(AppColors.lightOnSurface),
      bodySmall: style(AppColors.lightOnSurfaceVariant),
      labelLarge: style(AppColors.lightOnSurface, weight: FontWeight.w600),
      labelMedium: style(AppColors.lightOnSurfaceVariant, weight: FontWeight.w500),
      labelSmall: style(AppColors.lightOnSurfaceVariant, weight: FontWeight.w500),
    );
  }

  static ThemeData get lightTheme {
    const colorScheme = ColorScheme.light(
      primary: AppColors.primary,
      onPrimary: Colors.white,
      secondary: AppColors.amberAccent,
      onSecondary: AppColors.primary,
      primaryContainer: AppColors.mutedGreen,
      onPrimaryContainer: AppColors.primary,
      surface: AppColors.lightSurface,
      onSurface: AppColors.lightOnSurface,
      error: AppColors.error,
      onError: Colors.white,
    );

    final textTheme = _textTheme;

    return ThemeData(
      useMaterial3: true,
      fontFamily: _fontFamily,
      brightness: Brightness.light,
      colorScheme: colorScheme,
      scaffoldBackgroundColor: AppColors.lightBackground,
      textTheme: textTheme,
      progressIndicatorTheme: const ProgressIndicatorThemeData(
        color: AppColors.primary,
        linearTrackColor: AppColors.mutedGreen,
      ),
      appBarTheme: const AppBarTheme(
        centerTitle: false,
        elevation: 0,
        scrolledUnderElevation: 0.5,
        backgroundColor: AppColors.lightBackground,
        surfaceTintColor: AppColors.lightBackground,
        foregroundColor: AppColors.lightOnSurface,
        iconTheme: IconThemeData(color: AppColors.lightOnSurface),
        titleTextStyle: TextStyle(
          fontFamily: _fontFamily,
          fontFamilyFallback: _uiFallback,
          fontSize: 18,
          fontWeight: FontWeight.w700,
          color: AppColors.lightOnSurface,
        ),
      ),
      cardTheme: CardThemeData(
        elevation: 0,
        surfaceTintColor: Colors.white,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(16),
          side: BorderSide(color: AppColors.lightBorder),
        ),
        color: AppColors.lightCardBackground,
      ),
      elevatedButtonTheme: ElevatedButtonThemeData(
        style: ElevatedButton.styleFrom(
          elevation: 0,
          minimumSize: const Size(0, 48),
          padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 12),
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(10),
          ),
          backgroundColor: AppColors.primary,
          foregroundColor: Colors.white,
          textStyle: const TextStyle(
            fontFamily: _fontFamily,
            fontFamilyFallback: _uiFallback,
            fontSize: 14,
            fontWeight: FontWeight.w600,
          ),
        ),
      ),
      outlinedButtonTheme: OutlinedButtonThemeData(
        style: OutlinedButton.styleFrom(
          minimumSize: const Size(0, 48),
          padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(10),
          ),
          foregroundColor: AppColors.primary,
          side: const BorderSide(color: AppColors.mintBorder, width: 1),
          textStyle: const TextStyle(
            fontFamily: _fontFamily,
            fontFamilyFallback: _uiFallback,
            fontSize: 14,
            fontWeight: FontWeight.w600,
          ),
        ),
      ),
      textButtonTheme: TextButtonThemeData(
        style: TextButton.styleFrom(
          foregroundColor: AppColors.primary,
          textStyle: const TextStyle(
            fontFamily: _fontFamily,
            fontFamilyFallback: _uiFallback,
            fontWeight: FontWeight.w600,
          ),
        ),
      ),
      floatingActionButtonTheme: FloatingActionButtonThemeData(
        backgroundColor: AppColors.primary,
        foregroundColor: Colors.white,
        elevation: 2,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
      ),
      inputDecorationTheme: InputDecorationTheme(
        filled: true,
        fillColor: AppColors.lightInputFill,
        border: OutlineInputBorder(
          borderRadius: BorderRadius.circular(10),
          borderSide: BorderSide(color: AppColors.lightBorder),
        ),
        enabledBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(10),
          borderSide: BorderSide(color: AppColors.lightBorder),
        ),
        focusedBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(10),
          borderSide: const BorderSide(color: AppColors.primary, width: 1.5),
        ),
        errorBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(10),
          borderSide: const BorderSide(color: AppColors.error),
        ),
        contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 14),
      ),
      chipTheme: ChipThemeData(
        backgroundColor: Colors.white,
        selectedColor: AppColors.primary,
        checkmarkColor: Colors.white,
        labelStyle: const TextStyle(
          fontFamily: _fontFamily,
          fontFamilyFallback: _uiFallback,
          fontSize: 13,
          fontWeight: FontWeight.w600,
        ),
        side: const BorderSide(color: AppColors.mintBorder),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
      ),
      bottomSheetTheme: const BottomSheetThemeData(
        backgroundColor: Colors.white,
        surfaceTintColor: Colors.white,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.vertical(top: Radius.circular(20)),
        ),
      ),
      dialogTheme: DialogThemeData(
        backgroundColor: Colors.white,
        surfaceTintColor: Colors.white,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
      ),
      snackBarTheme: const SnackBarThemeData(
        behavior: SnackBarBehavior.floating,
        backgroundColor: AppColors.primary,
        contentTextStyle: TextStyle(
          fontFamily: _fontFamily,
          fontFamilyFallback: _uiFallback,
          color: Colors.white,
        ),
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.all(Radius.circular(10)),
        ),
      ),
    );
  }
}
