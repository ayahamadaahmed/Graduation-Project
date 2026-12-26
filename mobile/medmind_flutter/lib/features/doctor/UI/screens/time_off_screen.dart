import 'package:flutter/material.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/widgets/ambient_scaffold.dart';
import '../../../../core/widgets/status_banner.dart';

/// D-14. Requesting time off has no route in the backend yet (GAP-09), so the
/// screen explains that instead of pretending to submit.
class TimeOffScreen extends StatelessWidget {
  const TimeOffScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return AmbientScaffold(
      title: context.t('طلب إجازة', 'Request time off'),
      body: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        const SizedBox(height: T.s200),
        StatusBanner(
          kind: BannerKind.info,
          title: context.t('غير متاح في الباك إند بعد', 'Not in the backend yet'),
          body: context.t(
              'طلب الإجازة وتعديل مواعيد العمل غير متاحين لواجهات الطبيب حاليًا. اطلبها من مسؤول مقدم الخدمة، وستُضاف الشاشة عندما تتوفر الواجهة.',
              'Time off and working-hour edits have no doctor route yet. Ask your provider administrator, and this screen will be wired when the route exists.'),
        ),
        const SizedBox(height: T.s500),
        Text(context.t('ما يمكنك فعله الآن', 'What you can do now'),
            style: AppText.heading(ar)),
        const SizedBox(height: T.s200),
        Text(
          context.t(
              'راجع مواعيدك المتاحة في تبويب «جدولي»، واطلب من الاستقبال إيقاف يوم معيّن.',
              'Check your free slots in the Schedule tab, and ask the front desk to block a day.'),
          style: AppText.bodyM(ar),
        ),
      ]),
    );
  }
}
