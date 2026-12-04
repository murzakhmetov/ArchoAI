import 'package:flutter/material.dart';

import '../config/app_colors.dart';
import '../models/box_data.dart';
import 'glass_card.dart';

/// Shows the fan state the ESP32 reports and lets the user override it.
///
/// [state] is what the fans do now; [control] is what the app asked for.
/// Every change goes to [onChanged]; the parent writes it to Firebase.
class FanControlCard extends StatefulWidget {
  const FanControlCard({
    super.key,
    required this.state,
    required this.control,
    required this.onChanged,
    this.busy = false,
    this.clock = DateTime.now,
  });

  /// The ESP32 writes /box/state every 5 s: an older state means it is offline
  /// and the state shown is its last one, not what the fans do now.
  static const Duration staleAfter = Duration(seconds: 20);

  final FanState state;
  final FanControl control;
  final ValueChanged<FanControl> onChanged;
  final bool busy;
  final DateTime Function() clock;

  /// True when the ESP32 has not reported for [staleAfter] (or never).
  bool get espOffline {
    final at = state.updatedAt;
    return at == null || clock().difference(at) > staleAfter;
  }

  @override
  State<FanControlCard> createState() => _FanControlCardState();
}

class _FanControlCardState extends State<FanControlCard> with SingleTickerProviderStateMixin {
  late final AnimationController _spin;
  // Slider position while the finger is on it; null otherwise.
  double? _dragPower;

  @override
  void initState() {
    super.initState();
    _spin = AnimationController(vsync: this);
    _syncSpin();
  }

  @override
  void didUpdateWidget(covariant FanControlCard oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.state.fanOn != widget.state.fanOn ||
        oldWidget.state.fanPower != widget.state.fanPower) {
      _syncSpin();
    }
  }

  // Spin speed follows the real fan power: 2 s per turn at 1 %, 0.4 s at 100 %.
  void _syncSpin() {
    final t = widget.state;
    if (!t.fanOn || t.fanPower <= 0) {
      _spin.stop();
      return;
    }
    final ms = (2000 - (t.fanPower / 100) * 1600).round();
    _spin.duration = Duration(milliseconds: ms);
    _spin.repeat();
  }

  @override
  void dispose() {
    _spin.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final t = widget.state;
    final c = widget.control;
    final manual = c.mode == FanMode.manual;
    final offline = widget.espOffline;
    final spinning = !offline && t.fanOn && t.fanPower > 0;
    final stateColor = spinning ? AppColors.mint : AppColors.textSecondary;
    final lastSeen = t.updatedAt?.toLocal();
    final waiting = !offline && t.mode != c.mode;

    return GlassCard(
      padding: const EdgeInsets.all(20),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              RotationTransition(
                turns: _spin,
                child: Icon(Icons.toys_rounded, color: stateColor, size: 34),
              ),
              const SizedBox(width: 14),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      'ВЕНТИЛЯТОРЫ',
                      style: TextStyle(
                        color: AppColors.textPrimary.withValues(alpha: 0.8),
                        fontSize: 11,
                        fontWeight: FontWeight.w600,
                        letterSpacing: 1.5,
                      ),
                    ),
                    const SizedBox(height: 4),
                    Text(
                      offline
                          ? 'ESP32 не на связи'
                          : spinning
                              ? 'Работают · ${t.fanPower}%'
                              : 'Выключены',
                      key: const Key('fan-state'),
                      style: TextStyle(color: stateColor, fontSize: 18, fontWeight: FontWeight.w700),
                    ),
                  ],
                ),
              ),
              if (widget.busy)
                const SizedBox(
                  width: 16,
                  height: 16,
                  child: CircularProgressIndicator(strokeWidth: 2, color: AppColors.cyan),
                ),
            ],
          ),
          const SizedBox(height: 6),
          Text(
            offline
                ? (lastSeen == null
                    ? 'ESP32 ещё ни разу не прислал состояние'
                    : 'Последний ответ в ${_hms(lastSeen)}: ${t.mode == FanMode.auto ? 'авто' : 'ручной'}, '
                        '${t.fanOn && t.fanPower > 0 ? '${t.fanPower}%' : 'выкл'}. Проверьте питание и Wi-Fi ESP32.')
                : waiting
                    ? 'Режим ESP32: ${t.mode == FanMode.auto ? 'авто' : 'ручной'} · ждём, пока ESP32 примет команду'
                    : 'Режим ESP32: ${t.mode == FanMode.auto ? 'авто' : 'ручной'}',
            key: const Key('fan-esp-status'),
            style: TextStyle(color: offline ? AppColors.amber : AppColors.textTertiary, fontSize: 12),
          ),
          const Divider(color: AppColors.cardBorder, height: 28),
          _switchRow(
            key: const Key('fan-auto'),
            title: 'Авторежим',
            subtitle: 'ESP32 управляет по своему датчику',
            value: !manual,
            // Manual starts from what the fans do now, so the switch alone changes nothing.
            onChanged: (auto) => widget.onChanged(
              auto
                  ? c.copyWith(mode: FanMode.auto)
                  : c.copyWith(
                      mode: FanMode.manual,
                      enabled: t.fanOn,
                      power: t.fanPower > 0 ? t.fanPower : c.power,
                    ),
            ),
          ),
          if (manual) ...[
            const SizedBox(height: 8),
            _switchRow(
              key: const Key('fan-enabled'),
              title: 'Вентиляторы',
              subtitle: c.enabled ? 'Включены' : 'Выключены',
              value: c.enabled,
              onChanged: (on) => widget.onChanged(c.copyWith(enabled: on)),
            ),
            const SizedBox(height: 12),
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                const Text('Мощность', style: TextStyle(color: AppColors.textSecondary, fontSize: 13)),
                Text(
                  '${(_dragPower ?? c.power.toDouble()).round()}%',
                  style: const TextStyle(
                    color: AppColors.textPrimary,
                    fontSize: 13,
                    fontWeight: FontWeight.w600,
                  ),
                ),
              ],
            ),
            Slider(
              key: const Key('fan-power'),
              value: _dragPower ?? c.power.toDouble(),
              min: 0,
              max: 100,
              divisions: 20,
              activeColor: AppColors.cyan,
              inactiveColor: AppColors.surfaceLight,
              onChanged: c.enabled && !widget.busy ? (v) => setState(() => _dragPower = v) : null,
              // One write per gesture, not one per slider tick.
              onChangeEnd: (v) {
                setState(() => _dragPower = null);
                widget.onChanged(c.copyWith(power: v.round()));
              },
            ),
          ],
          const SizedBox(height: 4),
          const Text(
            'Команда применится, когда ESP32 прочитает её из Firebase (несколько секунд).',
            style: TextStyle(color: AppColors.textTertiary, fontSize: 11),
          ),
        ],
      ),
    );
  }

  static String _hms(DateTime t) =>
      [t.hour, t.minute, t.second].map((v) => v.toString().padLeft(2, '0')).join(':');

  Widget _switchRow({
    required Key key,
    required String title,
    required String subtitle,
    required bool value,
    required ValueChanged<bool> onChanged,
  }) {
    return Row(
      children: [
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(title, style: const TextStyle(color: AppColors.textPrimary, fontSize: 14, fontWeight: FontWeight.w600)),
              const SizedBox(height: 2),
              Text(subtitle, style: const TextStyle(color: AppColors.textSecondary, fontSize: 12)),
            ],
          ),
        ),
        Switch(
          key: key,
          value: value,
          activeThumbColor: AppColors.mint,
          onChanged: widget.busy ? null : onChanged,
        ),
      ],
    );
  }
}
