// r5-18: the fan icon must not spin while the card says the ESP32 is offline.
// The ESP32 loses power with fan_on = true; its last state stays in Firebase.
import 'package:archoai_app/models/box_data.dart';
import 'package:archoai_app/widgets/fan_control_card.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  var now = DateTime(2026, 12, 4, 17, 6);

  Widget card(FanState state) => MaterialApp(
        home: Scaffold(
          body: SingleChildScrollView(
            child: FanControlCard(
              state: state,
              control: const FanControl(),
              onChanged: (_) {},
              clock: () => now,
            ),
          ),
        ),
      );

  bool spinning(WidgetTester tester) =>
      (tester
          .widget<RotationTransition>(find.ancestor(of: find.byIcon(Icons.toys_rounded), matching: find.byType(RotationTransition)))
          .turns as AnimationController).isAnimating;

  setUp(() => now = DateTime(2026, 12, 4, 17, 6));

  testWidgets('built with a last state that is already old: not spinning', (tester) async {
    await tester.pumpWidget(card(FanState(
        fanOn: true, fanPower: 80, mode: FanMode.auto, updatedAt: now.subtract(const Duration(minutes: 5)))));

    expect(find.text('ESP32 не на связи'), findsOneWidget);
    expect(spinning(tester), isFalse);

    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('spins while fresh, stops by itself when the reports stop', (tester) async {
    final state = FanState(fanOn: true, fanPower: 80, mode: FanMode.auto, updatedAt: now.subtract(const Duration(seconds: 3)));
    await tester.pumpWidget(card(state));
    expect(find.text('Работают · 80%'), findsOneWidget);
    expect(spinning(tester), isTrue, reason: 'online: unchanged behaviour');

    // The same state stays on screen and the clock moves on: no new report.
    now = now.add(const Duration(minutes: 1));
    await tester.pump(const Duration(seconds: 6));
    expect(find.text('ESP32 не на связи'), findsOneWidget);
    expect(spinning(tester), isFalse);

    // The ESP32 is back with a new report: it spins again.
    await tester.pumpWidget(card(FanState(
        fanOn: true, fanPower: 80, mode: FanMode.auto, updatedAt: now.subtract(const Duration(seconds: 2)))));
    expect(find.text('Работают · 80%'), findsOneWidget);
    expect(spinning(tester), isTrue);

    await tester.pumpWidget(const SizedBox());
  });
}
