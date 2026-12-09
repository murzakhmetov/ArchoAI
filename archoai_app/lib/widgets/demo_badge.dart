import 'package:flutter/material.dart';

import '../config/app_colors.dart';
import '../config/localization.dart';

/// The DEMO chip of a tab that shows example values (DemoReadings), with a
/// short line saying why.
class DemoBadge extends StatelessWidget {
  const DemoBadge({super.key, this.note});

  /// Shown next to the chip; null: the chip alone.
  final String? note;

  @override
  Widget build(BuildContext context) {
    final chip = Container(
      key: const Key('demo-badge'),
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
      decoration: BoxDecoration(
        color: AppColors.amber.withValues(alpha: 0.14),
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: AppColors.amber.withValues(alpha: 0.5)),
      ),
      child: Text(
        S.current.demoChip,
        style: const TextStyle(
          color: AppColors.amber,
          fontSize: 10,
          fontWeight: FontWeight.w800,
          letterSpacing: 1.2,
        ),
      ),
    );
    final text = note;
    if (text == null) return chip;
    return Row(
      children: [
        chip,
        const SizedBox(width: 8),
        Expanded(
          child: Text(
            text,
            style: const TextStyle(color: AppColors.textTertiary, fontSize: 12, fontWeight: FontWeight.w500),
          ),
        ),
      ],
    );
  }
}
