import 'package:flutter/foundation.dart';

class ArtifactModel {
  final String id;
  final String name;
  final String imagePath;
  final String? modelUrl;
  final String? localModelPath;

  /// Photos of all turntable angles (0, 60, ..., 300 degrees), in turning
  /// order. Empty for artifacts that were not scanned on the turntable.
  final List<String> photoUrls;

  /// Tripo task that is generating (or generated) this artifact's 3D model and
  /// whose result is not saved on this device yet. Kept on this device only:
  /// it is not a column of the shared `artifacts` table.
  final String? tripoTaskId;
  final DateTime createdAt;

  /// Last change of the row on the server (artifacts.updated_at). Null for a
  /// row without it (older rows, a server without the column, local storage).
  final DateTime? updatedAt;
  final String status;
  
  // New archival fields
  final String type;
  final String material;
  final String era;
  final String purpose;
  final String condition;
  final double crackPercentage;

  /// Real size in millimetres, measured by the OAK-D depth camera on the
  /// turntable (largest / smallest horizontal size and height). Null when
  /// not measured (webcam scans, older artifacts, a server without the columns).
  final double? lengthMm;
  final double? widthMm;
  final double? heightMm;

  bool get hasDimensions => lengthMm != null && widthMm != null && heightMm != null;

  ArtifactModel({
    required this.id,
    required this.name,
    required this.imagePath,
    this.modelUrl,
    this.localModelPath,
    this.photoUrls = const [],
    this.tripoTaskId,
    required this.createdAt,
    this.updatedAt,
    this.status = 'pending',
    this.type = 'Unknown',
    this.material = 'Unknown',
    this.era = 'Unknown',
    this.purpose = 'Unknown',
    this.condition = 'Stable',
    this.crackPercentage = 0.0,
    this.lengthMm,
    this.widthMm,
    this.heightMm,
  });

  factory ArtifactModel.fromJson(Map<String, dynamic> json) {
    return ArtifactModel(
      id: json['id'] as String,
      name: json['name'] as String,
      imagePath: json['image_path'] as String? ?? json['imagePath'] as String,
      modelUrl: json['model_url'] as String? ?? json['modelUrl'] as String?,
      localModelPath: json['local_model_path'] as String? ?? json['localModelPath'] as String?,
      photoUrls: _stringList(json['photo_urls'] ?? json['photoUrls']),
      tripoTaskId: json['tripo_task_id'] as String?,
      createdAt: _date(json['created_at'] ?? json['createdAt']),
      updatedAt: _optionalDate(json['updated_at'] ?? json['updatedAt']),
      status: json['status'] as String? ?? 'pending',
      type: json['type'] as String? ?? 'Unknown',
      material: json['material'] as String? ?? 'Unknown',
      era: json['era'] as String? ?? 'Unknown',
      purpose: json['purpose'] as String? ?? 'Unknown',
      condition: json['condition'] as String? ?? 'Stable',
      crackPercentage: (json['crack_percentage'] as num? ?? 0.0).toDouble(),
      lengthMm: _mm(json['length_mm']),
      widthMm: _mm(json['width_mm']),
      heightMm: _mm(json['height_mm']),
    );
  }

  /// The rows that can be shown, in their order. One bad row (an empty id or
  /// name, a wrong type) is logged and left out; it must not fail the whole
  /// collection or the realtime stream.
  static List<ArtifactModel> parseRows(Iterable<Object?> rows) {
    final result = <ArtifactModel>[];
    for (final row in rows) {
      try {
        result.add(ArtifactModel.fromJson(Map<String, dynamic>.from(row as Map)));
      } catch (e) {
        debugPrint('Artifact row skipped (cannot be shown): $e');
      }
    }
    return result;
  }

  /// artifacts.created_at has no NOT NULL. A missing or unreadable date is
  /// the epoch: the row is kept, sorts after every dated one, and the date
  /// is not shown anywhere.
  static DateTime _date(Object? value) {
    final parsed = value is String ? DateTime.tryParse(value) : null;
    return parsed ?? DateTime.fromMillisecondsSinceEpoch(0, isUtc: true);
  }

  static DateTime? _optionalDate(Object? value) =>
      value is String ? DateTime.tryParse(value) : null;

  Map<String, dynamic> toJson() {
    return {
      'id': id,
      'name': name,
      'image_path': imagePath,
      'model_url': modelUrl,
      'local_model_path': localModelPath,
      'photo_urls': photoUrls,
      'tripo_task_id': tripoTaskId,
      'created_at': createdAt.toIso8601String(),
      'updated_at': updatedAt?.toIso8601String(),
      'status': status,
      'type': type,
      'material': material,
      'era': era,
      'purpose': purpose,
      'condition': condition,
      'crack_percentage': crackPercentage,
      'length_mm': lengthMm,
      'width_mm': widthMm,
      'height_mm': heightMm,
    };
  }

  ArtifactModel copyWith({
    String? id,
    String? name,
    String? imagePath,
    String? modelUrl,
    String? localModelPath,
    List<String>? photoUrls,
    String? tripoTaskId,
    DateTime? createdAt,
    DateTime? updatedAt,
    String? status,
    String? type,
    String? material,
    String? era,
    String? purpose,
    String? condition,
    double? crackPercentage,
    double? lengthMm,
    double? widthMm,
    double? heightMm,
    bool clearLocalModelPath = false,
    bool clearTripoTaskId = false,
  }) {
    return ArtifactModel(
      id: id ?? this.id,
      name: name ?? this.name,
      imagePath: imagePath ?? this.imagePath,
      modelUrl: modelUrl ?? this.modelUrl,
      localModelPath:
          clearLocalModelPath ? null : (localModelPath ?? this.localModelPath),
      photoUrls: photoUrls ?? this.photoUrls,
      tripoTaskId:
          clearTripoTaskId ? null : (tripoTaskId ?? this.tripoTaskId),
      createdAt: createdAt ?? this.createdAt,
      updatedAt: updatedAt ?? this.updatedAt,
      status: status ?? this.status,
      type: type ?? this.type,
      material: material ?? this.material,
      era: era ?? this.era,
      purpose: purpose ?? this.purpose,
      condition: condition ?? this.condition,
      crackPercentage: crackPercentage ?? this.crackPercentage,
      lengthMm: lengthMm ?? this.lengthMm,
      widthMm: widthMm ?? this.widthMm,
      heightMm: heightMm ?? this.heightMm,
    );
  }

  /// A positive number of millimetres, or null.
  static double? _mm(Object? value) {
    if (value is! num || value <= 0) return null;
    return value.toDouble();
  }

  /// Only non-empty strings; anything else (null, a server without the
  /// column, odd values) gives an empty list.
  static List<String> _stringList(Object? value) {
    if (value is! List) return const [];
    return [for (final item in value) if (item is String && item.isNotEmpty) item];
  }
}
