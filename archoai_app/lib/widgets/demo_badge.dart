import 'package:flutter/material.dart';

import '../config/app_colors.dart';
import '../config/localization.dart';

/// The line of a tab or screen that shows example values (DemoReadings): the
/// same small grey text as the "updated 5 s ago" line of real readings, so it
/// reads as a status, not an alarm, and still says the numbers are examples.
///
/// Fallback tests: `--dart-define=HIDE_DEMO_LABEL=true` builds an app without
/// this line. Release builds leave the flag off, so people always see that the
/// numbers are examples.
const bool kHideDemoLabel = bool.fromEnvironment('HIDE_DEMO_LABEL');

class DemoBadge extends StatelessWidget {
  const DemoBadge({super.key, this.note});

  /// The line to show; null: the short label alone (the detail screen's bar).
  final String? note;

  @override
  Widget build(BuildContext context) {
    if (kHideDemoLabel) return const SizedBox.shrink();
    return Text(
      note ?? S.current.demoShort,
      key: const Key('demo-badge'),
      style: const TextStyle(color: AppColors.textTertiary, fontSize: 12, fontWeight: FontWeight.w500),
    );
  }
}
