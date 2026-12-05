// app-5: the Supabase realtime stream of the artifacts list emits an error and
// closes after one failed re-fetch. The screen must subscribe again (with
// growing pauses, not in a loop), so later changes still reach the list.
// A fake source stands in for Supabase: no server, no network.
import 'dart:async';

import 'package:archoai_app/models/artifact_model.dart';
import 'package:archoai_app/screens/artifacts/artifacts_screen.dart';
import 'package:archoai_app/services/artifacts_source.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

ArtifactModel _artifact(String id, String name) =>
    ArtifactModel(id: id, name: name, imagePath: '', createdAt: DateTime.utc(2026, 12, 1));

class _Artifacts implements ArtifactsSource {
  _Artifacts(this.list);

  List<ArtifactModel> list;

  /// While true, every new stream fails at once, like a server whose
  /// realtime re-fetch keeps failing.
  bool streamsFail = false;

  final List<StreamController<List<ArtifactModel>>> streams = [];

  @override
  Future<List<ArtifactModel>> load() async => list;

  @override
  Stream<List<ArtifactModel>> stream() {
    final controller = StreamController<List<ArtifactModel>>();
    streams.add(controller);
    if (streamsFail) _fail(controller);
    return controller.stream;
  }
}

/// What the Supabase stream does after a failed re-fetch: an error, then done.
void _fail(StreamController<List<ArtifactModel>> controller) {
  controller.addError(Exception('realtime re-fetch failed'));
  controller.close();
}

Future<void> _pumpScreen(WidgetTester tester, _Artifacts source) async {
  tester.view.physicalSize = const Size(800, 2400);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(MaterialApp(home: ArtifactsScreen(artifactsSource: source)));
  await tester.pump();
}

void main() {
  testWidgets('a stream that failed is opened again and its updates reach the list', (tester) async {
    final source = _Artifacts([_artifact('a1', 'Амфора')]);
    await _pumpScreen(tester, source);
    expect(find.text('Амфора'), findsOneWidget);
    expect(source.streams, hasLength(1));

    _fail(source.streams.single);
    await tester.pump(const Duration(seconds: 4));
    expect(source.streams, hasLength(1), reason: 'not at once: no busy loop');

    await tester.pump(const Duration(seconds: 2));
    expect(source.streams, hasLength(2), reason: 'subscribed again after 5 s');

    // A change made on the server after the failure still reaches the screen
    // (the stream lists the newest artifact first).
    source.streams.last.add([_artifact('a2', 'Новая находка'), _artifact('a1', 'Амфора')]);
    await tester.pump();
    await tester.pump();
    expect(find.text('Новая находка'), findsOneWidget);

    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('a stream that keeps failing is retried with growing pauses and stops with the screen', (tester) async {
    final source = _Artifacts([_artifact('a1', 'Амфора')])..streamsFail = true;
    await _pumpScreen(tester, source);
    for (var i = 0; i < 300; i++) {
      await tester.pump(const Duration(seconds: 1));
    }

    // 5 minutes: at 0, 5, 15, 35, 75, 135, 195 and 255 s.
    expect(source.streams.length, inInclusiveRange(4, 10));

    await tester.pumpWidget(const SizedBox());
    final count = source.streams.length;
    await tester.pump(const Duration(minutes: 5));
    expect(source.streams.length, count, reason: 'nothing runs after the screen is gone');
  });
}
