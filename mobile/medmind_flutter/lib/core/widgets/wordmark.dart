import 'package:flutter/material.dart';

import '../theme/tokens.dart';

/// "Med" in ink + "Mind" in terracotta. [onDark] swaps to light colours.
class Wordmark extends StatelessWidget {
  const Wordmark({super.key, this.size = 28, this.onDark = false});
  final double size;
  final bool onDark;

  @override
  Widget build(BuildContext context) {
    final base = TextStyle(
      fontFamily: 'Alexandria',
      fontSize: size,
      fontWeight: FontWeight.w700,
      height: 1.2,
    );
    return Directionality(
      textDirection: TextDirection.ltr,
      child: Text.rich(
        TextSpan(children: [
          TextSpan(
              text: 'Med',
              style: base.copyWith(
                  color: onDark ? T.textOnFocusPrimary : T.textPrimary)),
          TextSpan(
              text: 'Mind',
              style: base.copyWith(color: onDark ? T.terra300 : T.terra600)),
        ]),
        semanticsLabel: 'MedMind',
      ),
    );
  }
}
