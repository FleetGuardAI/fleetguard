import 'package:flutter/material.dart';
import '../config/theme/app_colors.dart';

class FilterOption {
  const FilterOption({required this.value, required this.label});
  final String value;
  final String label;
}

class FilterPanel extends StatelessWidget {
  const FilterPanel({
    super.key,
    required this.options,
    required this.selectedValue,
    required this.onSelected,
  });

  final List<FilterOption> options;
  final String selectedValue;
  final ValueChanged<String> onSelected;

  @override
  Widget build(BuildContext context) {
    return SizedBox(
      height: 44,
      child: ListView.separated(
        scrollDirection: Axis.horizontal,
        padding: const EdgeInsets.symmetric(horizontal: 16),
        itemCount: options.length,
        separatorBuilder: (_, __) => const SizedBox(width: 8),
        itemBuilder: (context, index) {
          final opt = options[index];
          final selected = opt.value == selectedValue;
          return ChoiceChip(
            label: Text(opt.label),
            selected: selected,
            selectedColor: AppColors.mutedGreen,
            backgroundColor: Colors.white,
            labelStyle: TextStyle(
              color: selected ? AppColors.primaryDark : AppColors.slate,
              fontWeight: selected ? FontWeight.w700 : FontWeight.w500,
              fontSize: 13,
            ),
            side: BorderSide(
              color: selected ? AppColors.primary : AppColors.lightBorder,
            ),
            onSelected: (_) => onSelected(opt.value),
          );
        },
      ),
    );
  }
}
