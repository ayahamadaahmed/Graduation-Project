import 'package:flutter/material.dart';

import '../config/app_config.dart';
import '../l10n/l10n.dart';
import '../theme/app_theme.dart';
import '../theme/tokens.dart';

/// Preview builds only (--dart-define=DEMO_LOGIN=true): one thin strip above
/// every screen, so nothing reached through the demo sign-in can be mistaken
/// for a real session.
///
/// [AppConfig.demoLogin] is a compile-time constant, so in a normal build this
/// widget is a pass-through and the strip does not exist at all.
class DemoRibbon extends StatelessWidget {
  const DemoRibbon({super.key, required this.child});
  final Widget child;

  @override
  Widget build(BuildContext context) {
    if (!AppConfig.demoLogin) return child;
    final ar = context.isAr;
    return Column(
      children: [
        Material(
          color: T.warningBg,
          child: SafeArea(
            bottom: false,
            child: Padding(
              padding: const EdgeInsets.symmetric(
                  horizontal: T.s300, vertical: 4),
              child: Row(
                mainAxisAlignment: MainAxisAlignment.center,
                children: [
                  const Icon(Icons.science_outlined,
                      size: 14, color: T.warning),
                  const SizedBox(width: 6),
                  Flexible(
                    child: Text(
                      context.t(
                          'بيانات تجريبية — نسخة معاينة بدون خادم',
                          'Demo data — preview build without a server'),
                      textAlign: TextAlign.center,
                      style: AppText.labelS(ar, T.warning)
                          .copyWith(fontWeight: FontWeight.w700),
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
        // The strip already covers the status-bar inset; screens below it
        // should not pad for the notch a second time.
        Expanded(
          child: MediaQuery.removePadding(
            context: context,
            removeTop: true,
            child: child,
          ),
        ),
      ],
    );
  }
}
