import 'package:flutter/material.dart';

import '../theme/tokens.dart';
import '../util/nav.dart';

/// White rounded back button. The chevron points to the start side's
/// opposite in both directions (mirrors with RTL).
class RoundBackButton extends StatelessWidget {
  const RoundBackButton({super.key, this.onPressed, this.onDark = false});
  final VoidCallback? onPressed;
  final bool onDark;

  @override
  Widget build(BuildContext context) {
    final rtl = Directionality.of(context) == TextDirection.rtl;
    return Semantics(
      button: true,
      label: rtl ? 'رجوع' : 'Back',
      child: InkWell(
        borderRadius: BorderRadius.circular(T.rM),
        onTap: onPressed ?? () => popToRoot(context),
        child: Container(
          width: 44,
          height: 44,
          decoration: BoxDecoration(
            color: onDark ? Colors.white.withValues(alpha: .12) : T.surface,
            borderRadius: BorderRadius.circular(T.rM),
            border: Border.all(color: onDark ? Colors.white.withValues(alpha: .18) : T.borderSubtle),
            boxShadow: onDark ? null : T.elevation1,
          ),
          child: Icon(
            rtl ? Icons.chevron_right : Icons.chevron_left,
            size: 22,
            color: onDark ? T.textOnFocusPrimary : T.textPrimary,
          ),
        ),
      ),
    );
  }
}
