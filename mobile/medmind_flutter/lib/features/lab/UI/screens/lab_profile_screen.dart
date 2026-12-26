import 'package:flutter/material.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../staff_auth/UI/widgets/staff_account_screen.dart';

/// The laboratory's own account: role, organisation and sign out.
class LabProfileScreen extends StatelessWidget {
  const LabProfileScreen({super.key});

  @override
  Widget build(BuildContext context) {
    return StaffAccountScreen(
      title: context.t('حسابي', 'My account'),
      note: context.t(
          'بوابة المعمل تعمل الآن على بيانات تجريبية: حجوزات المعمل، وسحب العينات، وإدخال النتائج، وقائمة التقارير والمراجعة والإصدار. لا يوجد ربط بالخادم بعد، ودور «المراجع التشخيصي» مُفعّل في هذا العرض فقط.',
          'The laboratory portal runs on demo data for now: lab bookings, specimen collection, result entry and the report queue with review and release. There is no backend wiring yet, and the diagnostic reviewer role is enabled for this demo only.'),
    );
  }
}
