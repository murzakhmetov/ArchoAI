/// Where an artifact was found: one row of public.artifact_locations
/// (migration 20261203000002). Kept apart from ArtifactModel on purpose: the
/// artifacts table and its writes never carry location columns.
class ArtifactLocation {
  final String artifactId;
  final double latitude;
  final double longitude;

  /// Horizontal accuracy of the GPS fix, metres.
  final double? accuracy;
  final DateTime? updatedAt;

  const ArtifactLocation({
    required this.artifactId,
    required this.latitude,
    required this.longitude,
    this.accuracy,
    this.updatedAt,
  });

  static double? _number(Object? value) {
    if (value is num) return value.isFinite ? value.toDouble() : null;
    if (value is String) {
      final parsed = double.tryParse(value.trim());
      return parsed != null && parsed.isFinite ? parsed : null;
    }
    return null;
  }

  /// The accuracy the database accepts (check: null or 0..100000 m), else null.
  static double? _validAccuracy(double? value) =>
      value == null || !value.isFinite || value < 0 || value > 100000 ? null : value;

  /// Null for a row without a usable position.
  static ArtifactLocation? fromJson(Map<String, dynamic> json) {
    final id = json['artifact_id'];
    final lat = _number(json['latitude']);
    final lng = _number(json['longitude']);
    if (id is! String || id.isEmpty || lat == null || lng == null) return null;
    if (lat < -90 || lat > 90 || lng < -180 || lng > 180) return null;
    final accuracy = _number(json['accuracy']);
    return ArtifactLocation(
      artifactId: id,
      latitude: lat,
      longitude: lng,
      accuracy: _validAccuracy(accuracy),
      updatedAt: DateTime.tryParse(json['updated_at']?.toString() ?? ''),
    );
  }

  /// Body of the upsert (updated_at is set by the database).
  Map<String, dynamic> toUpsertJson() => {
        'artifact_id': artifactId,
        'latitude': latitude,
        'longitude': longitude,
        // An invalid value would fail the whole upsert (check constraint).
        'accuracy': _validAccuracy(accuracy),
      };

  /// About 1 m precision.
  String get coordinatesText => '${latitude.toStringAsFixed(5)}, ${longitude.toStringAsFixed(5)}';

  Uri get mapsUri => Uri.https('www.google.com', '/maps/search/', {
        'api': '1',
        'query': '${latitude.toStringAsFixed(6)},${longitude.toStringAsFixed(6)}',
      });
}

/// [fetched] (a fresh read) merged into [current]: per artifact the row with the
/// later updatedAt wins, so a read that started before a save finished does not
/// put the old position back. Rows only in [current] are kept.
Map<String, ArtifactLocation> mergeLocations(
  Map<String, ArtifactLocation> current,
  Map<String, ArtifactLocation> fetched,
) {
  final merged = Map<String, ArtifactLocation>.of(current);
  fetched.forEach((id, row) {
    final mine = merged[id];
    final mineAt = mine?.updatedAt;
    final theirsAt = row.updatedAt;
    if (mine == null || mineAt == null || (theirsAt != null && !theirsAt.isBefore(mineAt))) {
      merged[id] = row;
    }
  });
  return merged;
}
