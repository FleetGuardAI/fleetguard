import 'dart:ui';
import 'package:flutter/material.dart';
import '../config/theme/app_colors.dart';

/// Clean white/glassmorphic card container with crisp green-tinted border.
class InformationCard extends StatelessWidget {
  const InformationCard({
    super.key,
    required this.child,
    this.padding = const EdgeInsets.all(16),
    this.margin,
    this.onTap,
    this.glass = false,
    this.borderColor,
    this.gradient,
  });

  final Widget child;
  final EdgeInsetsGeometry padding;
  final EdgeInsetsGeometry? margin;
  final VoidCallback? onTap;
  final bool glass;
  final Color? borderColor;
  final Gradient? gradient;

  @override
  Widget build(BuildContext context) {
    Widget cardBody = Container(
      padding: padding,
      decoration: BoxDecoration(
        color: gradient != null
            ? null
            : (glass ? AppColors.glassSurface : AppColors.lightCardBackground),
        gradient: gradient,
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: borderColor ?? AppColors.lightBorder),
        boxShadow: AppColors.cardShadow,
      ),
      child: child,
    );

    if (glass) {
      cardBody = ClipRRect(
        borderRadius: BorderRadius.circular(18),
        child: BackdropFilter(
          filter: ImageFilter.blur(sigmaX: 10, sigmaY: 10),
          child: cardBody,
        ),
      );
    }

    if (onTap != null) {
      cardBody = InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(18),
        child: cardBody,
      );
    }

    if (margin != null) {
      cardBody = Padding(padding: margin!, child: cardBody);
    }
    return cardBody;
  }
}
