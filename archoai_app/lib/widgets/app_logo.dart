import 'package:flutter/material.dart';

/// The ArchoAI logo (pixel art, light letters for the dark theme).
class AppLogo extends StatelessWidget {
  const AppLogo({super.key, this.width, this.height});

  static const String asset = 'assets/images/logo.png';

  final double? width;
  final double? height;

  @override
  Widget build(BuildContext context) {
    return Image.asset(
      asset,
      width: width,
      height: height,
      fit: BoxFit.contain,
      filterQuality: FilterQuality.medium,
      semanticLabel: 'ArchoAI',
      // Missing asset (e.g. an old build cache): show the name instead of a red box.
      errorBuilder: (context, error, stack) => Text(
        'ARCHO AI',
        style: TextStyle(
          color: Colors.white,
          fontSize: (height ?? 28) * 0.7,
          fontWeight: FontWeight.w900,
          letterSpacing: 2,
        ),
      ),
    );
  }
}
