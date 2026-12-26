import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/prefs/app_settings_cubit.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/widgets/ambient_scaffold.dart';
import '../../../../core/widgets/app_button.dart';
import '../../../../core/widgets/wordmark.dart';
import 'choose_experience_screen.dart';

/// S-02. Language switch applies immediately (RTL/LTR).
class WelcomeScreen extends StatelessWidget {
  const WelcomeScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return AmbientScaffold(
      showBack: false,
      scroll: false,
      bottom: AppButton(
        label: context.tr('continue'),
        onPressed: () => Navigator.of(context).push(
            MaterialPageRoute(builder: (_) => const ChooseExperienceScreen())),
      ),
      body: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const SizedBox(height: T.s500),
          const Align(
              alignment: AlignmentDirectional.centerStart,
              child: Wordmark(size: 28)),
          const Spacer(),
          Text(context.tr('welcome.title'), style: AppText.displayM(ar)),
          const SizedBox(height: T.s400),
          Text(context.tr('welcome.body'),
              style: AppText.bodyL(ar, T.textSecondary)),
          const Spacer(),
          Text(context.tr('language'), style: AppText.labelS(ar)),
          const SizedBox(height: T.s200),
          const _LanguageSwitch(),
          const SizedBox(height: T.s400),
        ],
      ),
    );
  }
}

class _LanguageSwitch extends StatelessWidget {
  const _LanguageSwitch();

  @override
  Widget build(BuildContext context) {
    final code = context.watch<AppSettingsCubit>().state.locale.languageCode;
    Widget seg(String label, String c) {
      final sel = code == c;
      return Expanded(
        child: Semantics(
          button: true,
          selected: sel,
          child: GestureDetector(
            onTap: () => context.read<AppSettingsCubit>().setLanguage(c),
            child: AnimatedContainer(
              duration: T.dQuick,
              height: 40,
              alignment: Alignment.center,
              decoration: BoxDecoration(
                color: sel ? T.surface : Colors.transparent,
                borderRadius: BorderRadius.circular(T.rS),
                boxShadow: sel ? T.elevation1 : null,
              ),
              child: Text(label,
                  style: AppText.labelM(c == 'ar', T.textPrimary)
                      .copyWith(fontWeight: sel ? FontWeight.w600 : FontWeight.w400)),
            ),
          ),
        ),
      );
    }

    return Container(
      padding: const EdgeInsets.all(4),
      decoration: BoxDecoration(
          color: T.sunken, borderRadius: BorderRadius.circular(T.rM)),
      child: Row(children: [seg('English', 'en'), seg('العربية', 'ar')]),
    );
  }
}
