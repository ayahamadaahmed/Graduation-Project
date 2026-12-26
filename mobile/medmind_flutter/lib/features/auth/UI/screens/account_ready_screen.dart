import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/widgets/ambient_scaffold.dart';
import '../../../../core/widgets/app_button.dart';
import '../../../../core/widgets/focus_panel.dart';
import '../../state/auth_bloc.dart';
import '../../state/auth_event.dart';
import '../../state/auth_state.dart';

/// P-04. "Start" signs the user in with the credentials just verified.
/// Explains the two account levels: phone code is NOT identity verification.
class AccountReadyScreen extends StatelessWidget {
  const AccountReadyScreen(
      {super.key, required this.nationalId, required this.password});
  final String nationalId;
  final String password;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return BlocConsumer<AuthBloc, AuthState>(
      // On failure go back to the sign-in screen (first route).
      listenWhen: (p, c) => c.error != null && !identical(p.error, c.error),
      listener: (context, state) =>
          Navigator.of(context).popUntil((r) => r.isFirst),
      builder: (context, state) => AmbientScaffold(
        showBack: false,
        bottom: Column(mainAxisSize: MainAxisSize.min, children: [
          AppButton(
            label: context.tr('start'),
            loading: state.busy,
            onPressed: () => context
                .read<AuthBloc>()
                .add(LoginSubmitted(nationalId, password)),
          ),
          TextButton(
            onPressed: () => showDialog<void>(
              context: context,
              builder: (c) => AlertDialog(
                content: Text(c.tr('ready.id.body')),
                actions: [
                  TextButton(
                      onPressed: () => Navigator.pop(c),
                      child: Text(c.tr('ok')))
                ],
              ),
            ),
            child: Text(context.tr('ready.how'),
                style: AppText.labelM(ar, T.forest700)),
          ),
        ]),
        body: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            const SizedBox(height: T.s500),
            FocusPanel(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Icon(Icons.check, color: T.terra300, size: 26),
                  const SizedBox(height: T.s300),
                  Text(context.tr('ready.title'),
                      style: AppText.displayM(ar, T.textOnFocusPrimary)),
                  const SizedBox(height: T.s200),
                  Text(context.tr('ready.sub'),
                      style: AppText.bodyS(ar, T.textOnFocusSecondary)),
                ],
              ),
            ),
            const SizedBox(height: T.s600),
            const Divider(color: T.borderSubtle, height: 1),
            const SizedBox(height: T.s400),
            Text(context.tr('ready.levels'), style: AppText.heading(ar)),
            const SizedBox(height: T.s300),
            _Level(
              icon: Icons.check,
              done: true,
              title: context.tr('ready.phone'),
              body: context.tr('ready.phone.body'),
            ),
            const Divider(color: T.borderSubtle, height: 24),
            _Level(
              icon: Icons.badge_outlined,
              done: false,
              title: context.tr('ready.id'),
              body: context.tr('ready.id.body'),
            ),
          ],
        ),
      ),
    );
  }
}

class _Level extends StatelessWidget {
  const _Level(
      {required this.icon,
      required this.done,
      required this.title,
      required this.body});
  final IconData icon;
  final bool done;
  final String title;
  final String body;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Container(
          width: 36,
          height: 36,
          decoration: BoxDecoration(
            color: done ? T.forest50 : T.sunken,
            borderRadius: BorderRadius.circular(T.rM),
          ),
          child: Icon(icon, size: 18, color: done ? T.forest700 : T.lime600),
        ),
        const SizedBox(width: T.s300),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(title, style: AppText.labelM(ar).copyWith(fontSize: 15)),
              const SizedBox(height: 2),
              Text(body, style: AppText.bodyS(ar)),
            ],
          ),
        ),
      ],
    );
  }
}
