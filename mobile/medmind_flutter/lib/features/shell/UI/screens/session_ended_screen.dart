import 'package:flutter/material.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/widgets/ambient_scaffold.dart';
import '../../../../core/widgets/app_button.dart';

/// S-06.
class SessionEndedScreen extends StatelessWidget {
  const SessionEndedScreen({super.key, required this.onSignIn});
  final VoidCallback onSignIn;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return AmbientScaffold(
      showBack: false,
      scroll: false,
      bottom: AppButton(label: context.tr('signin.title'), onPressed: onSignIn),
      body: Column(
        mainAxisAlignment: MainAxisAlignment.center,
        children: [
          Container(
            width: 76,
            height: 76,
            decoration: BoxDecoration(
              color: T.surface,
              shape: BoxShape.circle,
              border: Border.all(color: T.borderSubtle),
            ),
            child: const Icon(Icons.lock_outline, size: 30, color: T.forest700),
          ),
          const SizedBox(height: T.s400),
          Text(context.tr('session.title'),
              textAlign: TextAlign.center, style: AppText.titleSection(ar)),
          const SizedBox(height: T.s200),
          Text(context.tr('session.body'),
              textAlign: TextAlign.center, style: AppText.bodyS(ar)),
        ],
      ),
    );
  }
}
