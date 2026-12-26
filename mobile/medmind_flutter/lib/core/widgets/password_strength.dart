import 'package:flutter/material.dart';

import '../theme/tokens.dart';

/// 4-segment meter. Local hint only; the server rule is min 10 chars.
class PasswordStrengthBar extends StatelessWidget {
  const PasswordStrengthBar({super.key, required this.password});
  final String password;

  static int score(String p) {
    if (p.isEmpty) return 0;
    var s = 0;
    if (p.length >= 10) s++;
    if (p.length >= 14) s++;
    if (RegExp(r'[A-Za-z]').hasMatch(p) && RegExp(r'\d').hasMatch(p)) s++;
    if (RegExp(r'[^A-Za-z0-9]').hasMatch(p)) s++;
    return s;
  }

  @override
  Widget build(BuildContext context) {
    final sc = score(password);
    return Row(
      children: List.generate(4, (i) {
        return Expanded(
          child: Container(
            height: 4,
            margin: EdgeInsetsDirectional.only(end: i == 3 ? 0 : 6),
            decoration: BoxDecoration(
              color: i < sc ? T.forest500 : T.lime200,
              borderRadius: BorderRadius.circular(2),
            ),
          ),
        );
      }),
    );
  }
}
