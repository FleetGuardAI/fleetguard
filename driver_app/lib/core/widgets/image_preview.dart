import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';
import 'package:flutter/material.dart';
import '../config/theme/app_colors.dart';

/// Safely renders network URLs, data URIs (`data:image/...;base64,...`), or local file paths.
class ImagePreview extends StatelessWidget {
  const ImagePreview({
    super.key,
    required this.source,
    this.height = 180,
    this.width = double.infinity,
    this.fit = BoxFit.cover,
    this.borderRadius = 14,
  });

  final String? source;
  final double height;
  final double width;
  final BoxFit fit;
  final double borderRadius;

  Uint8List? _tryDecodeDataUri(String raw) {
    try {
      final commaIdx = raw.indexOf(',');
      if (commaIdx == -1) return null;
      return base64Decode(raw.substring(commaIdx + 1));
    } catch (_) {
      return null;
    }
  }

  Widget _placeholder(String text) {
    return Container(
      height: height,
      width: width,
      decoration: BoxDecoration(
        color: AppColors.lightInputFill,
        borderRadius: BorderRadius.circular(borderRadius),
        border: Border.all(color: AppColors.lightBorder),
      ),
      child: Column(
        mainAxisAlignment: MainAxisAlignment.center,
        children: [
          const Icon(Icons.image_not_supported_outlined, color: AppColors.coolGray, size: 30),
          const SizedBox(height: 6),
          Text(text, style: const TextStyle(fontSize: 12, color: AppColors.coolGray)),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final s = source?.trim() ?? '';
    if (s.isEmpty) {
      return _placeholder('No image attached');
    }

    Widget img;
    if (s.startsWith('data:image/')) {
      final bytes = _tryDecodeDataUri(s);
      if (bytes == null) return _placeholder('Preview unavailable');
      img = Image.memory(
        bytes,
        height: height,
        width: width,
        fit: fit,
        errorBuilder: (_, __, ___) => _placeholder('Preview unavailable'),
      );
    } else if (s.startsWith('http://') || s.startsWith('https://')) {
      img = Image.network(
        s,
        height: height,
        width: width,
        fit: fit,
        loadingBuilder: (_, child, progress) {
          if (progress == null) return child;
          return SizedBox(
            height: height,
            width: width,
            child: const Center(child: CircularProgressIndicator(strokeWidth: 2)),
          );
        },
        errorBuilder: (_, __, ___) => _placeholder('Unable to load image'),
      );
    } else {
      final file = File(s);
      if (!file.existsSync()) {
        return _placeholder('File reference saved');
      }
      img = Image.file(
        file,
        height: height,
        width: width,
        fit: fit,
        errorBuilder: (_, __, ___) => _placeholder('Unable to open file'),
      );
    }

    return ClipRRect(
      borderRadius: BorderRadius.circular(borderRadius),
      child: img,
    );
  }
}
