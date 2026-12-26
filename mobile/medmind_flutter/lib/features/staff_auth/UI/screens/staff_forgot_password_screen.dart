import 'package:flutter/material.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/widgets/ambient_scaffold.dart';
import '../../../../core/widgets/status_banner.dart';

/// ST-07. Staff password reset has no endpoint yet, so this is guidance only
/// and says so plainly.
class StaffForgotPasswordScreen extends StatelessWidget {
  const StaffForgotPasswordScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return AmbientScaffold(
      title: context.t('نسيت كلمة المرور', 'Forgot password'),
      body: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        const SizedBox(height: T.s200),
        StatusBanner(
          kind: BannerKind.info,
          title: context.t('إعادة التعيين من مسؤول الحساب',
              'Reset by your administrator'),
          body: context.t(
              'لا يوجد حاليًا إعادة تعيين ذاتية لكلمات مرور الطاقم. تواصل مع مسؤول الحساب في مقدم الخدمة ليعيد تعيينها لك، ثم سجّل الدخول هنا.',
              'Self-service reset for staff passwords is not available yet. Ask your provider administrator to reset it for you, then sign in here.'),
        ),
        const SizedBox(height: T.s500),
        Text(context.t('ما تحتاجه', 'What you need'), style: AppText.heading(ar)),
        const SizedBox(height: T.s300),
        for (final line in [
          context.t('كود المؤسسة (من مسؤول الحساب).', 'The organisation code (from your administrator).'),
          context.t('بريد العمل المسجّل في الدعوة.', 'The work e-mail your invitation was sent to.'),
          context.t('تطبيق المصادقة إن كان مفعّلًا على حسابك.', 'Your authenticator app, if it is already set up.'),
        ])
          Padding(
            padding: const EdgeInsets.only(bottom: T.s200),
            child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
              const Icon(Icons.circle, size: 6, color: T.terra500),
              const SizedBox(width: T.s300),
              Expanded(child: Text(line, style: AppText.bodyM(ar))),
            ]),
          ),
      ]),
    );
  }
}
