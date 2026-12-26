import 'package:flutter/material.dart';

import '../l10n/l10n.dart';
import '../theme/app_theme.dart';
import '../theme/tokens.dart';
import 'round_back_button.dart';

/// Limestone page with the warm "patient" ambient light at the top.
class AmbientBackground extends StatelessWidget {
  const AmbientBackground({super.key, required this.child});
  final Widget child;

  @override
  Widget build(BuildContext context) {
    return Stack(children: [
      const Positioned.fill(child: ColoredBox(color: T.bgPrimary)),
      Positioned.fill(
        child: DecoratedBox(
          decoration: BoxDecoration(
            gradient: RadialGradient(
              center: const Alignment(0, -1.25),
              radius: 1.0,
              colors: [
                const Color(0xFFFFFAEF).withValues(alpha: .96),
                const Color(0xFFFFFAEF).withValues(alpha: 0),
              ],
            ),
          ),
        ),
      ),
      Positioned.fill(
        child: DecoratedBox(
          decoration: BoxDecoration(
            gradient: RadialGradient(
              center: const Alignment(1.0, -1.1),
              radius: .7,
              colors: [
                T.terra500.withValues(alpha: .07),
                T.terra500.withValues(alpha: 0),
              ],
            ),
          ),
        ),
      ),
      child,
    ]);
  }
}

/// Standard screen: ambient background, optional round back button and
/// title, scrollable body and an optional sticky bottom action area.
class AmbientScaffold extends StatelessWidget {
  const AmbientScaffold({
    super.key,
    required this.body,
    this.title,
    this.showBack = true,
    this.bottom,
    this.padding = const EdgeInsets.fromLTRB(T.s500, 0, T.s500, T.s600),
    this.scroll = true,
  });

  final Widget body;
  final String? title;
  final bool showBack;
  final Widget? bottom;
  final EdgeInsets padding;
  final bool scroll;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final content = Padding(padding: padding, child: body);
    return Scaffold(
      backgroundColor: T.bgPrimary,
      resizeToAvoidBottomInset: true,
      body: AmbientBackground(
        child: SafeArea(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              if (showBack || title != null)
                Padding(
                  padding: const EdgeInsets.fromLTRB(T.s400, T.s300, T.s400, T.s200),
                  child: Row(children: [
                    if (showBack) ...[
                      const RoundBackButton(),
                      const SizedBox(width: T.s300),
                    ],
                    if (title != null)
                      Expanded(
                        child: Text(title!,
                            style: AppText.titleSection(ar),
                            semanticsLabel: title),
                      )
                    else
                      const Spacer(),
                  ]),
                ),
              Expanded(
                child: scroll ? SingleChildScrollView(child: content) : content,
              ),
              if (bottom != null)
                Padding(
                  padding: const EdgeInsets.fromLTRB(T.s500, T.s200, T.s500, T.s500),
                  child: bottom,
                ),
            ],
          ),
        ),
      ),
    );
  }
}
