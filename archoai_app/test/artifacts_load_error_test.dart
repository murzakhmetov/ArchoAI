// r5-17: when the collection cannot be loaded (server down at start), the
// screen must say so and offer a retry, not claim "no artifacts on this server"
// and invite the user to add the first one.
import 'package:archoai_app/models/artifact_model.dart';
import 'package:archoai_app/screens/artifacts/artifacts_screen.dart';
import 'package:archoai_app/services/artifacts_source.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

class _Source implements ArtifactsSource {
  /// While true, load() fails like a server that cannot be reached.
  bool down = true;
  List<ArtifactModel> list = const [];
  int loads = 0;

  @override
  Future<List<ArtifactModel>> load() async {
    loads++;
    if (down) throw Exception('server not reachable');
    return list;
  }

  @override
  Stream<List<ArtifactModel>> stream() => const Stream.empty();
}

Future<void> _pump(WidgetTester tester, _Source source) async {
  tester.view.physicalSize = const Size(800, 2400);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(MaterialApp(home: ArtifactsScreen(artifactsSource: source)));
  await tester.pump();
  await tester.pump();
}

void main() {
  testWidgets('a failed first load shows an error with a retry button, not the empty state', (tester) async {
    final source = _Source();
    await _pump(tester, source);
    // Let the snackbar go: the body alone must tell the truth.
    await tester.pump(const Duration(seconds: 10));

    expect(find.byKey(const Key('artifacts-load-failed')), findsOneWidget);
    expect(find.text('Повторить'), findsOneWidget);
    expect(find.textContaining('пока нет артефактов'), findsNothing);

    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('Retry loads again and shows the artifacts', (tester) async {
    final source = _Source();
    await _pump(tester, source);

    source.down = false;
    source.list = [ArtifactModel(id: 'a1', name: 'Амфора', imagePath: '', createdAt: DateTime.utc(2026, 12, 1))];
    await tester.tap(find.text('Повторить'));
    await tester.pump();
    await tester.pump();

    expect(source.loads, 2);
    expect(find.byKey(const Key('artifacts-load-failed')), findsNothing);
    expect(find.text('Амфора'), findsOneWidget);

    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('a server that really has no artifacts still says so', (tester) async {
    final source = _Source()..down = false;
    await _pump(tester, source);

    expect(find.textContaining('пока нет артефактов'), findsOneWidget);
    expect(find.byKey(const Key('artifacts-load-failed')), findsNothing);

    await tester.pumpWidget(const SizedBox());
  });
}
