import 'package:flutter/material.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/widgets/ambient_scaffold.dart';
import '../../../../core/widgets/app_button.dart';
import 'activate_screen.dart';

/// P-46. No public sign-up (DEC-03 A): the front desk creates the record.
class NewToMedMindScreen extends StatelessWidget {
  const NewToMedMindScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    Widget step(int n, String t, String b) => Padding(
          padding: const EdgeInsets.symmetric(vertical: T.s300),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Container(
                width: 32,
                height: 32,
                alignment: Alignment.center,
                decoration: const BoxDecoration(
                    color: T.forest50, shape: BoxShape.circle),
                child: Text('$n', style: AppText.value(T.forest700)),
              ),
              const SizedBox(width: T.s300),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(t, style: AppText.labelM(ar).copyWith(fontSize: 15)),
                    const SizedBox(height: 2),
                    Text(b, style: AppText.bodyS(ar)),
                  ],
                ),
              ),
            ],
          ),
        );
    return AmbientScaffold(
      bottom: Column(mainAxisSize: MainAxisSize.min, children: [
        AppButton(
          label: context.tr('new.find'),
          onPressed: () => ScaffoldMessenger.of(context)
              .showSnackBar(SnackBar(content: Text(context.tr('soon')))),
        ),
        const SizedBox(height: T.s300),
        AppButton(
          kind: AppButtonKind.secondary,
          label: context.tr('new.activate'),
          onPressed: () => Navigator.of(context).push(
              MaterialPageRoute(builder: (_) => const ActivateScreen())),
        ),
      ]),
      body: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const SizedBox(height: T.s200),
          Text(context.tr('new.title'), style: AppText.displayM(ar)),
          const SizedBox(height: T.s300),
          Text(context.tr('new.body'), style: AppText.bodyM(ar, T.textSecondary)),
          const SizedBox(height: T.s400),
          const Divider(color: T.borderSubtle, height: 1),
          step(1, context.tr('new.1'), context.tr('new.1b')),
          const Divider(color: T.borderSubtle, height: 1),
          step(2, context.tr('new.2'), context.tr('new.2b')),
          const Divider(color: T.borderSubtle, height: 1),
          step(3, context.tr('new.3'), context.tr('new.3b')),
          const SizedBox(height: T.s400),
          Container(
            padding: const EdgeInsets.all(T.s400),
            decoration: BoxDecoration(
              color: T.surface,
              borderRadius: BorderRadius.circular(T.rL),
              border: Border.all(color: T.borderSubtle),
            ),
            child: Row(children: [
              const Icon(Icons.search, size: 20, color: T.textTertiary),
              const SizedBox(width: T.s300),
              Expanded(
                  child: Text(context.tr('new.browse'),
                      style: AppText.bodyS(ar))),
            ]),
          ),
        ],
      ),
    );
  }
}
