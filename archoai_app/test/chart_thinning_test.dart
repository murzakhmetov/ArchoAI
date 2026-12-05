// thinForChart: a day of readings (about 14 400) is drawn with a few hundred
// points that keep the shape, the extremes and the newest reading (app-7).
import 'package:archoai_app/screens/dashboard/metric_detail_screen.dart';
import 'package:flutter_test/flutter_test.dart';

List<ChartPoint> _points(int count, double Function(int i) value, {Duration step = const Duration(seconds: 6)}) {
  final start = DateTime.utc(2026, 12, 5);
  return [for (var i = 0; i < count; i++) (time: start.add(step * i), value: value(i))];
}

void main() {
  test('a short series is drawn as it is', () {
    final points = _points(120, (i) => i.toDouble());
    expect(thinForChart(points), same(points));
  });

  test('a long series keeps at most maxPoints points, in time order', () {
    final points = _points(14400, (i) => (i % 50).toDouble());
    final thinned = thinForChart(points, maxPoints: 300);

    expect(thinned.length, lessThanOrEqualTo(300));
    expect(thinned.length, greaterThan(200), reason: 'about two points per bucket');
    for (var i = 1; i < thinned.length; i++) {
      expect(thinned[i].time.isAfter(thinned[i - 1].time), isTrue, reason: 'at $i');
    }
  });

  test('the first and the newest reading are always kept', () {
    final points = _points(5000, (i) => i == 4999 ? -7.0 : 20.0);
    final thinned = thinForChart(points, maxPoints: 100);

    expect(thinned.first, points.first);
    expect(thinned.last, points.last);
  });

  test('every bucket keeps its lowest and its highest reading', () {
    // One short spike and one short dip somewhere in the middle.
    final points = _points(10000, (i) => i == 3333 ? 99.0 : (i == 6666 ? -99.0 : 20.0));
    final values = thinForChart(points, maxPoints: 50).map((p) => p.value).toList();

    expect(values, contains(99.0));
    expect(values, contains(-99.0));
  });

  test('only real readings: every kept point is one of the input points', () {
    final points = _points(3000, (i) => (i * 7 % 13).toDouble());
    final input = points.toSet();
    for (final p in thinForChart(points, maxPoints: 64)) {
      expect(input, contains(p));
    }
  });

  test('readings that all share one time do not break it', () {
    final at = DateTime.utc(2026, 12, 5);
    final points = [for (var i = 0; i < 1000; i++) (time: at, value: i.toDouble())];
    final thinned = thinForChart(points, maxPoints: 100);

    expect(thinned.length, lessThanOrEqualTo(100));
    expect(thinned.first, points.first);
    expect(thinned.last, points.last);
  });
}
