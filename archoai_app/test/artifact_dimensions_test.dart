import 'package:archoai_app/models/artifact_model.dart';
import 'package:archoai_app/screens/artifacts/artifacts_screen.dart';
import 'package:flutter_test/flutter_test.dart';

Map<String, dynamic> row([Map<String, dynamic> extra = const {}]) => {
      'id': 'a1',
      'name': 'Cup',
      'image_path': 'http://pi/x.jpg',
      'created_at': '2026-12-03T05:00:00Z',
      ...extra,
    };

void main() {
  test('sizes from the OAK-D scan are read', () {
    final a = ArtifactModel.fromJson(row({'length_mm': 92.4, 'width_mm': 70, 'height_mm': 105.6}));
    expect(a.hasDimensions, isTrue);
    expect(a.lengthMm, 92.4);
    expect(a.widthMm, 70.0);
    expect(formatDimensions(a), contains('92 × 70 × 106'));
  });

  test('older rows and servers without the columns have no sizes', () {
    for (final extra in [<String, dynamic>{}, {'length_mm': null, 'width_mm': 1, 'height_mm': 2}, {'length_mm': 0, 'width_mm': 1, 'height_mm': 2}]) {
      final a = ArtifactModel.fromJson(row(extra));
      expect(a.hasDimensions, isFalse);
      expect(formatDimensions(a), '');
    }
  });

  test('sizes survive the local cache', () {
    final a = ArtifactModel.fromJson(row({'length_mm': 92, 'width_mm': 70, 'height_mm': 105}));
    final b = ArtifactModel.fromJson(a.toJson());
    expect([b.lengthMm, b.widthMm, b.heightMm], [92.0, 70.0, 105.0]);
    expect(a.copyWith(name: 'x').heightMm, 105.0);
  });
}
