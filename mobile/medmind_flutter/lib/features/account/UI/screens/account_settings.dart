import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/prefs/app_settings_cubit.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/widgets/kit.dart';

/// P-44 App settings.
class AppSettingsScreen extends StatelessWidget {
  const AppSettingsScreen({super.key});
  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final s = context.watch<AppSettingsCubit>().state;
    final cubit = context.read<AppSettingsCubit>();
    return PageFrame(
      child: Column(children: [
        AppTopBar(title: context.t('الإعدادات', 'Settings')),
        Expanded(child: ListView(padding: screenPad, children: [
          SectionTitle(context.t('اللغة', 'Language')),
          SegmentTabs(labels: const ['العربية', 'English'], index: ar ? 0 : 1, onChanged: (i) => cubit.setLanguage(i == 0 ? 'ar' : 'en')),
          SectionTitle(context.t('حجم الخط', 'Text size')),
          SegmentTabs(labels: [context.t('عادي', 'Normal'), context.t('كبير', 'Large'), context.t('أكبر', 'Larger')], index: s.textScale >= 1.3 ? 2 : s.textScale >= 1.15 ? 1 : 0, onChanged: (i) => cubit.setTextScale(const [1.0, 1.15, 1.3][i])),
          const SizedBox(height: T.s300),
          SectionTitle(context.t('الأمان', 'Security')),
          ListGroup(children: [
            NavRow(title: context.t('الدخول بالبصمة', 'Sign in with biometrics'), subtitle: context.t('قريبًا', 'Coming soon'), icon: Icons.fingerprint, chevron: false, trailing: Opacity(opacity: .4, child: AppSwitch(value: false, onChanged: (_) {}))),
          ]),
          SectionTitle(context.t('حول', 'About')),
          ListGroup(children: [
            KvRow(context.t('الإصدار', 'Version'), '1.0.0', mono: true),
            NavRow(title: context.t('التبديل إلى تطبيق المختصين', 'Switch to the professional app'), icon: Icons.swap_horiz, onTap: () async {
              await confirmDialog(context, destructive: false, title: context.t('تطبيق المختصين', 'Professional app'), body: context.t('حسابات الأطباء والموظفين تعمل من تطبيق منفصل. ثبّته من المتجر ثم سجّل الدخول به.', 'Doctor and staff accounts use a separate app. Install it from the store and sign in there.'), confirm: context.t('حسنًا', 'OK'), cancel: context.t('إغلاق', 'Close'));
            }),
          ]),
          const SizedBox(height: T.s800),
        ])),
      ]),
    );
  }
}
