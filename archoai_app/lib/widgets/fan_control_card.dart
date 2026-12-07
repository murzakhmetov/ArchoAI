import 'dart:async';

import 'package:flutter/material.dart';

import '../config/app_colors.dart';
import '../config/localization.dart';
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
  // Going offline is a matter of time, not of a new state: look again now and then.
  Timer? _offlineCheck;

  @override
  void initState() {
    super.initState();
    _spin = AnimationController(vsync: this);
    _syncSpin();
    _offlineCheck = Timer.periodic(const Duration(seconds: 5), (_) {
      if (!mounted) return;
      _syncSpin();
      setState(() {});
    });
  }

  @override
  void didUpdateWidget(covariant FanControlCard oldWidget) {
    super.didUpdateWidget(oldWidget);
    _syncSpin();
  }

  // Spin speed follows the real fan power: 2 s per turn at 1 %, 0.4 s at 100 %.
  // An ESP32 that is offline does not turn the fans: its last state is not spun.
  void _syncSpin() {
    final t = widget.state;
    if (widget.espOffline || !t.fanOn || t.fanPower <= 0) {
      _spin.stop();
      return;
    }
    final duration = Duration(milliseconds: (2000 - (t.fanPower / 100) * 1600).round());
    if (_spin.isAnimating && _spin.duration == duration) return;
    _spin.duration = duration;
    _spin.repeat();
  }

  @override
  void dispose() {
    _offlineCheck?.cancel();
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
                      S.current.fansTitle,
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
                          ? S.current.espOffline
                          : spinning
                              ? S.current.fansRunning(t.fanPower)
                              : S.current.fansOff,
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
                    ? S.current.espNeverReported
                    : S.current.espLastReply(
                        _hms(lastSeen),
                        t.mode == FanMode.auto ? S.current.modeAuto : S.current.modeManual,
                        t.fanOn && t.fanPower > 0 ? '${t.fanPower}%' : S.current.powerOffShort,
                      ))
                : waiting
                    ? S.current.espModeWaiting(t.mode == FanMode.auto ? S.current.modeAuto : S.current.modeManual)
                    : S.current.espMode(t.mode == FanMode.auto ? S.current.modeAuto : S.current.modeManual),
            key: const Key('fan-esp-status'),
            style: TextStyle(color: offline ? AppColors.amber : AppColors.textTertiary, fontSize: 12),
          ),
          const Divider(color: AppColors.cardBorder, height: 28),
          _switchRow(
            key: const Key('fan-auto'),
            title: S.current.autoModeTitle,
            subtitle: S.current.autoModeHint,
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
              title: S.current.fansSwitchTitle,
              subtitle: c.enabled ? S.current.fansOn : S.current.fansOff,
              value: c.enabled,
              onChanged: (on) => widget.onChanged(c.copyWith(enabled: on)),
            ),
            const SizedBox(height: 12),
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                Text(S.current.fanPower, style: const TextStyle(color: AppColors.textSecondary, fontSize: 13)),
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
          Text(
            S.current.fanCommandNote,
            style: const TextStyle(color: AppColors.textTertiary, fontSize: 11),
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
