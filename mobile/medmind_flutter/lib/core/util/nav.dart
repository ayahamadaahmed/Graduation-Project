import 'package:flutter/material.dart';

/// Back goes straight to the root of the current stack instead of unwinding
/// page by page (Youssef's note from testing, Dec 2).
void popToRoot(BuildContext context) {
  final nav = Navigator.of(context);
  if (nav.canPop()) nav.popUntil((r) => r.isFirst);
}
