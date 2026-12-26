import 'package:flutter/material.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../staff_auth/UI/widgets/staff_account_screen.dart';

/// The front desk's own account: role, organisation and sign out.
class ReceptionProfileScreen extends StatelessWidget {
  const ReceptionProfileScreen({super.key});

  @override
  Widget build(BuildContext context) {
    return StaffAccountScreen(
      title: context.t('حسابي', 'My account'),
      note: context.t(
          'بوابة الاستقبال تعمل الآن على بيانات تجريبية: قائمة اليوم، وتسجيل الحضور، والإنهاء، وقائمة التصعيدات. لا يوجد ربط بالخادم بعد، وأي تغيير يظهر داخل التطبيق فقط.',
          'The front-desk portal runs on demo data for now: the day board, check-in, complete and the escalation queue. There is no backend wiring yet, so every change stays inside the app.'),
    );
  }
}
