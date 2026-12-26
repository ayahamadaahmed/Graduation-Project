import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/config/app_config.dart';
import '../../../../core/l10n/l10n.dart';
import '../../../../core/session/session_kind.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/widgets/app_button.dart';
import '../../../../core/widgets/kit.dart';
import '../../../staff_auth/UI/widgets/staff_sign_out.dart';
import '../../../staff_auth/state/staff_auth_bloc.dart';
import 'break_glass_screen.dart';
import 'referrals_screen.dart';
import 'time_off_screen.dart';

/// The doctor's own account: who is signed in, against which organisation,
/// and which API this build talks to.
class DoctorProfileScreen extends StatelessWidget {
  const DoctorProfileScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final staff = context.watch<StaffAuthBloc>().state;
    final profile = staff.profile;
    final initials = StaffRole.label(profile?.role, ar);
    return PageFrame(
      child: ListView(padding: screenPad, children: [
        Padding(
          padding: const EdgeInsets.only(top: T.s400, bottom: T.s300),
          child: Text(context.t('حسابي', 'My account'), style: AppText.titlePage(ar)),
        ),
        AppCard(
          child: Row(children: [
            Avatar(initials.length >= 2 ? initials.substring(0, 2) : initials),
            const SizedBox(width: T.s300),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(StaffRole.label(profile?.role, ar), style: AppText.heading(ar)),
                const SizedBox(height: 2),
                Text(
                  staff.tenant == null
                      ? context.t('مؤسسة غير معروفة', 'Unknown organisation')
                      : context.t('المؤسسة: {t}', 'Organisation: {t}')
                          .replaceAll('{t}', staff.tenant!),
                  style: AppText.helper(ar),
                ),
              ]),
            ),
          ]),
        ),
        const SizedBox(height: T.s400),
        AppCard(
          child: Column(children: [
            KvRow(context.t('الدور', 'Role'), StaffRole.label(profile?.role, ar)),
            if (profile?.doctorId != null)
              KvRow(context.t('ملف الطبيب', 'Doctor id'), profile!.doctorId, mono: true),
            KvRow(context.t('كود المؤسسة', 'Organisation code'), staff.tenant, mono: true),
            KvRow(context.t('مقدم الخدمة', 'Provider'), profile?.providerId, mono: true),
            KvRow(context.t('العضوية', 'Membership'), profile?.membershipId, mono: true),
            KvRow(context.t('واجهة الـ API', 'API base URL'), AppConfig.baseUrl, mono: true),
          ]),
        ),
        const SizedBox(height: T.s400),
        ListGroup(children: [
          NavRow(
            title: context.t('الإحالات المُرسَلة', 'Referrals sent'),
            icon: Icons.send_outlined,
            onTap: () => pushIn(context, const ReferralsScreen()),
          ),
          NavRow(
            title: context.t('وصول طارئ', 'Emergency access'),
            icon: Icons.lock_outline,
            onTap: () => pushIn(context, const BreakGlassScreen()),
          ),
          NavRow(
            title: context.t('طلب إجازة', 'Request time off'),
            icon: Icons.event_busy_outlined,
            onTap: () => pushIn(context, const TimeOffScreen()),
          ),
        ]),
        const SizedBox(height: T.s600),
        AppButton(
          label: context.t('تسجيل الخروج', 'Sign out'),
          kind: AppButtonKind.secondary,
          onPressed: () => confirmStaffSignOut(context),
        ),
        const SizedBox(height: T.s600),
      ]),
    );
  }
}
