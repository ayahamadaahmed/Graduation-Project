import 'package:flutter/material.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/widgets/wordmark.dart';

/// S-01. Shown while the session is restored.
/// Positions measured from S-01__Splash-bootstrap.png (390x844 pt frame):
/// wordmark cap-top at y=389, 48pt, progress bar at y=462 (120x2.5, 72 dark +
/// 48 terra), tagline baseline 53pt above the bottom edge.
class SplashScreen extends StatelessWidget {
  const SplashScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return Scaffold(
      body: LayoutBuilder(builder: (context, c) {
        final h = c.maxHeight;
        return Container(
          decoration: const BoxDecoration(gradient: T.focusGradient),
          child: Stack(children: [
            // soft light from the top-right corner, as in the design
            Positioned.fill(
              child: DecoratedBox(
                decoration: BoxDecoration(
                  gradient: RadialGradient(
                    center: Alignment.topRight,
                    radius: 0.9,
                    colors: [
                      const Color(0xFF1C3D33).withValues(alpha: .9),
                      const Color(0xFF1C3D33).withValues(alpha: 0),
                    ],
                  ),
                ),
              ),
            ),
            Positioned(
              top: h * (379 / 844),
              left: 0,
              right: 0,
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  const Wordmark(size: 48, onDark: true),
                  const SizedBox(height: 25),
                  SizedBox(
                    width: 120,
                    height: 2.5,
                    child: Directionality(
                      textDirection: TextDirection.ltr,
                      child: Row(children: [
                        Container(width: 72, color: const Color(0xFF334D46)),
                        Container(width: 48, color: T.terra300),
                      ]),
                    ),
                  ),
                ],
              ),
            ),
            Positioned(
              left: 0,
              right: 0,
              bottom: 48,
              child: Text(context.tr('tagline'),
                  textAlign: TextAlign.center,
                  style: AppText.helper(ar, T.textOnFocusSecondary)),
            ),
          ]),
        );
      }),
    );
  }
}
