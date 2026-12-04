import 'package:flutter/material.dart';

import '../config/app_colors.dart';
import '../config/localization.dart';
import '../models/artifact_location.dart';

/// "Location: 43.23890, 76.88970 (±12 m)" with a button that sets it from the
/// phone's GPS. Without a location it says "not set" and offers the button.
class ArtifactLocationRow extends StatelessWidget {
  const ArtifactLocationRow({
    super.key,
    required this.location,
    required this.onOpenMap,
    required this.onSetFromPhone,
    this.busy = false,
  });

  final ArtifactLocation? location;
  final ValueChanged<ArtifactLocation> onOpenMap;
  final VoidCallback onSetFromPhone;

  /// A position is being taken or saved.
  final bool busy;

  @override
  Widget build(BuildContext context) {
    final loc = location;
    final accuracy = loc?.accuracy;
    final line = Row(
      children: [
        const Icon(Icons.location_on_rounded, color: AppColors.mint, size: 16),
        const SizedBox(width: 8),
        Text(
          '${S.current.location}: ',
          style: const TextStyle(color: AppColors.textTertiary, fontSize: 12),
        ),
        Expanded(
          child: loc == null
              ? Text(
                  S.current.locationNotSet,
                  style: const TextStyle(color: AppColors.textSecondary, fontSize: 12),
                  overflow: TextOverflow.ellipsis,
                )
              : InkWell(
                  key: const Key('artifact-location-map'),
                  onTap: () => onOpenMap(loc),
                  borderRadius: BorderRadius.circular(8),
                  child: Padding(
                    padding: const EdgeInsets.symmetric(vertical: 4),
                    child: Text(
                      accuracy == null
                          ? loc.coordinatesText
                          : '${loc.coordinatesText} (${S.current.locationAccuracy(accuracy.round())})',
                      style: const TextStyle(
                        color: AppColors.mint,
                        fontSize: 12,
                        fontWeight: FontWeight.w700,
                        decoration: TextDecoration.underline,
                        decorationColor: AppColors.mint,
                      ),
                      overflow: TextOverflow.ellipsis,
                    ),
                  ),
                ),
        ),
        if (busy)
          const Padding(
            padding: EdgeInsets.all(8),
            child: SizedBox(
              width: 16,
              height: 16,
              child: CircularProgressIndicator(strokeWidth: 2, color: AppColors.mint),
            ),
          )
        else if (loc != null)
          IconButton(
            key: const Key('artifact-location-set'),
            onPressed: onSetFromPhone,
            tooltip: S.current.locationUpdateFromPhone,
            icon: const Icon(Icons.my_location_rounded, size: 18, color: AppColors.mint),
            visualDensity: VisualDensity.compact,
          ),
      ],
    );
    if (loc != null || busy) return line;
    // Without a location the button gets its own line: next to the label it
    // does not fit on a phone.
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        line,
        TextButton.icon(
          key: const Key('artifact-location-set'),
          onPressed: onSetFromPhone,
          icon: const Icon(Icons.my_location_rounded, size: 16),
          label: Text(S.current.locationFromPhone, style: const TextStyle(fontSize: 12)),
          style: TextButton.styleFrom(
            foregroundColor: AppColors.mint,
            visualDensity: VisualDensity.compact,
          ),
        ),
      ],
    );
  }
}
