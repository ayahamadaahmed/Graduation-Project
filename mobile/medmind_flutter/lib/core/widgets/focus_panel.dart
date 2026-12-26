import 'package:flutter/material.dart';

import '../theme/tokens.dart';

/// Forest "focus" panel with warm and cool glow. One per screen at most.
class FocusPanel extends StatelessWidget {
  const FocusPanel({super.key, required this.child, this.padding});
  final Widget child;
  final EdgeInsetsGeometry? padding;

  @override
  Widget build(BuildContext context) {
    return Container(
      decoration: BoxDecoration(
        gradient: T.focusGradient,
        borderRadius: BorderRadius.circular(T.rXl),
        boxShadow: [
          BoxShadow(
            color: T.forest950.withValues(alpha: .35),
            blurRadius: 40,
            spreadRadius: -20,
            offset: const Offset(0, 24),
          ),
        ],
      ),
      child: ClipRRect(
        borderRadius: BorderRadius.circular(T.rXl),
        child: Stack(children: [
          Positioned.fill(
            child: DecoratedBox(
              decoration: BoxDecoration(
                gradient: RadialGradient(
                  center: const Alignment(1.0, -1.2),
                  radius: .9,
                  colors: [
                    T.terra300.withValues(alpha: .24),
                    T.terra300.withValues(alpha: 0)
                  ],
                ),
              ),
            ),
          ),
          Positioned.fill(
            child: DecoratedBox(
              decoration: BoxDecoration(
                gradient: RadialGradient(
                  center: const Alignment(-1.1, 1.3),
                  radius: .9,
                  colors: [
                    T.forest300.withValues(alpha: .20),
                    T.forest300.withValues(alpha: 0)
                  ],
                ),
              ),
            ),
          ),
          Padding(
            padding: padding ?? const EdgeInsets.all(T.s600),
            child: child,
          ),
        ]),
      ),
    );
  }
}
