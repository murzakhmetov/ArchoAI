import 'artifact_model.dart';

/// How long a row may stay in 'processing' before the app stops waiting for
/// its 3D model (the scanner waits for Tripo for 15 minutes at most).
const Duration modelStaleAfter = Duration(minutes: 20);

/// Decides whether the scanner is still making the 3D model of an artifact.
///
/// A row is "being made" when its status is 'processing', it has no model
/// link and no model on this device, and it is not stale. Stale needs two
/// facts: this app has seen the row in 'processing' for more than 20 minutes,
/// AND its last change on the server (updated_at, else created_at) is more
/// than 20 minutes before the clock. The first alone would fire when the app
/// is opened late; the second alone would fire on a device whose clock is
/// hours behind (a Raspberry Pi without a clock battery). When that change
/// is in the future of the device clock (the clock is behind), only the
/// first fact applies, otherwise the row could never go stale.
///
/// The "first seen in processing" times live in memory only.
class ModelProgress {
  ModelProgress({DateTime Function()? clock}) : _clock = clock ?? DateTime.now;

  final DateTime Function() _clock;
  final Map<String, DateTime> _firstSeen = {};
  final Map<String, ArtifactModel> _rows = {};

  /// Call with every list of rows the screen gets. Rows that are no longer
  /// 'processing' (or are gone) are forgotten.
  void observe(Iterable<ArtifactModel> rows) {
    final processing = <String>{};
    for (final row in rows) {
      if (row.status != 'processing') continue;
      processing.add(row.id);
      _firstSeen.putIfAbsent(row.id, _clock);
      _rows[row.id] = row;
    }
    _firstSeen.removeWhere((id, _) => !processing.contains(id));
    _rows.removeWhere((id, _) => !processing.contains(id));
  }

  /// True while at least one remembered row is still being made (not stale).
  bool get isWatching => _rows.values.any(isMaking);

  /// True when the 3D model of [row] is being made by the scanner.
  bool isMaking(ArtifactModel row) {
    if (row.status != 'processing') return false;
    if (_hasText(row.modelUrl) || _hasText(row.localModelPath)) return false;
    final now = _clock();
    final seen = _firstSeen.putIfAbsent(row.id, () => now);
    final changed = row.updatedAt ?? row.createdAt;
    final seenLong = now.difference(seen) > modelStaleAfter;
    // A change in the future means the device clock is behind: ignore it.
    final changedLong = changed.isAfter(now) || now.difference(changed) > modelStaleAfter;
    final stale = seenLong && changedLong;
    return !stale;
  }

  static bool _hasText(String? value) => value != null && value.isNotEmpty;
}

/// The viewer's model link: the local copy wins, then the live row's link.
/// Empty when there is nothing to show yet.
String viewerModelSource({required String? localSource, required ArtifactModel row}) {
  if (localSource != null && localSource.isNotEmpty) return localSource;
  final url = row.modelUrl;
  return url != null && url.isNotEmpty ? url : '';
}
