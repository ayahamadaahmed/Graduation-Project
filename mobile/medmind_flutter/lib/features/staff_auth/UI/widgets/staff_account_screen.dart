import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/config/app_config.dart';
import '../../../../core/l10n/l10n.dart';
import '../../../../core/session/session_kind.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/widgets/app_button.dart';
import '../../../../core/widgets/kit.dart';
import '../../state/staff_auth_bloc.dart';
import 'staff_sign_out.dart';

/// The account tab of the front-desk and laboratory portals: who is signed in,
/// against which organisation, and which API this build talks to.
class StaffAccountScreen extends StatelessWidget {
  const StaffAccountScreen({
    super.key,
    required this.title,
    required this.note,
  });

  final String title;

  /// What this portal can and cannot do yet, shown above the sign-out button.
  final String note;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final staff = context.watch<StaffAuthBloc>().state;
    final profile = staff.profile;
    final role = StaffRole.label(profile?.role, ar);
    return PageFrame(
      child: ListView(padding: screenPad, children: [
        Padding(
          padding: const EdgeInsets.only(top: T.s400, bottom: T.s300),
          child: Text(title, style: AppText.titlePage(ar)),
        ),
        AppCard(
          child: Row(children: [
            Avatar(role.length >= 2 ? role.substring(0, 2) : role),
            const SizedBox(width: T.s300),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(role, style: AppText.heading(ar)),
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
            KvRow(context.t('الدور', 'Role'), role),
            KvRow(context.t('كود المؤسسة', 'Organisation code'), staff.tenant, mono: true),
            KvRow(context.t('مقدم الخدمة', 'Provider'), profile?.providerId, mono: true),
            KvRow(context.t('العضوية', 'Membership'), profile?.membershipId, mono: true),
            KvRow(context.t('واجهة الـ API', 'API base URL'), AppConfig.baseUrl, mono: true),
          ]),
        ),
        const SizedBox(height: T.s400),
        NoteCard(
          icon: Icons.info_outline,
          title: context.t('ما تعرضه هذه البوابة الآن', 'What this portal shows today'),
          body: note,
        ),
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
