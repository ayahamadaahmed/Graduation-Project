import 'package:flutter/material.dart';

import '../l10n/l10n.dart';
import '../theme/app_theme.dart';
import '../theme/tokens.dart';

enum AppButtonKind { primary, accent, secondary, ghost, destructive }

/// Button per design spec: m = 48, l = 56. Loading keeps its label and shows
/// a spinner. Disabled uses the limestone-200 fill.
class AppButton extends StatelessWidget {
  const AppButton({
    super.key,
    required this.label,
    required this.onPressed,
    this.kind = AppButtonKind.primary,
    this.loading = false,
    this.icon,
    this.height = 52,
    this.onFocusPanel = false,
  });

  final String label;
  final VoidCallback? onPressed;
  final AppButtonKind kind;
  final bool loading;
  final IconData? icon;
  final double height;
  final bool onFocusPanel;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final enabled = onPressed != null && !loading;
    Color bg, fg;
    BorderSide? side;
    switch (kind) {
      case AppButtonKind.primary:
        bg = T.actionPrimary;
        fg = Colors.white;
      case AppButtonKind.accent:
        bg = T.actionAccent;
        fg = Colors.white;
      case AppButtonKind.destructive:
        bg = T.destructive;
        fg = Colors.white;
      case AppButtonKind.secondary:
        bg = Colors.transparent;
        fg = T.forest700;
        side = const BorderSide(color: T.borderDefault);
      case AppButtonKind.ghost:
        bg = Colors.transparent;
        fg = T.forest700;
    }
    if (onFocusPanel) {
      bg = kind == AppButtonKind.ghost ? Colors.transparent : T.lime0;
      fg = T.forest800;
    }
    // Disabled (not loading) -> limestone fill; loading keeps the colour.
    final disabledLook = onPressed == null && !loading;
    if (disabledLook &&
        (kind == AppButtonKind.primary ||
            kind == AppButtonKind.accent ||
            kind == AppButtonKind.destructive)) {
      bg = T.actionPrimaryDisabled;
      fg = T.textDisabled;
    }
    final style = AppText.labelM(ar, fg).copyWith(fontSize: 16);
    return Semantics(
      button: true,
      enabled: enabled,
      label: label,
      child: SizedBox(
        height: height,
        width: double.infinity,
        child: Material(
          color: bg,
          borderRadius: BorderRadius.circular(T.rM),
          elevation: 0,
          child: InkWell(
            borderRadius: BorderRadius.circular(T.rM),
            onTap: enabled ? onPressed : null,
            child: Ink(
              decoration: BoxDecoration(
                borderRadius: BorderRadius.circular(T.rM),
                border: side == null ? null : Border.fromBorderSide(side),
                boxShadow: (kind == AppButtonKind.primary && !disabledLook)
                    ? T.elevation2
                    : null,
              ),
              child: Center(
                child: Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    if (icon != null && !loading) ...[
                      Icon(icon, size: 20, color: fg),
                      const SizedBox(width: T.s200),
                    ],
                    Text(label, style: style),
                    if (loading) ...[
                      const SizedBox(width: T.s300),
                      SizedBox(
                        width: 16,
                        height: 16,
                        child: CircularProgressIndicator(
                            strokeWidth: 2, color: fg),
                      ),
                    ],
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}
