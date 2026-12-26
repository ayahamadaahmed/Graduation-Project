import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/session/session_kind.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/widgets/ambient_scaffold.dart';
import '../../../../core/widgets/app_button.dart';
import '../../../../core/widgets/focus_panel.dart';
import '../../state/staff_auth_bloc.dart';
import '../../state/staff_auth_event.dart';

/// ST-08. The account is valid, but this role has no portal in the app.
class StaffAccessDeniedScreen extends StatelessWidget {
  const StaffAccessDeniedScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final state = context.watch<StaffAuthBloc>().state;
    final role = state.role;
    return AmbientScaffold(
      showBack: false,
      bottom: AppButton(
        label: context.t('تسجيل الخروج', 'Sign out'),
        kind: AppButtonKind.secondary,
        onPressed: () =>
            context.read<StaffAuthBloc>().add(const StaffLogoutRequested()),
      ),
      body: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        const SizedBox(height: T.s400),
        FocusPanel(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            const Icon(Icons.lock_outline, color: T.terra300, size: 30),
            const SizedBox(height: T.s300),
            Text(context.t('هذا التطبيق للأطباء والاستقبال والمعمل',
                    'This app is for doctors, the front desk and the lab'),
                style: AppText.titleSection(ar, T.textOnFocusPrimary)),
            const SizedBox(height: T.s200),
            Text(
              context.t(
                  'حسابك مسجّل بدور «{role}»، وهذا الإصدار يعرض شاشات الطبيب والاستقبال والمعمل. استخدم البوابة المخصصة لدورك أو راجع مسؤول الحساب.',
                  'Your account has the role "{role}", and this build carries the doctor, front-desk and lab screens. Use the surface for your role, or ask your administrator.'),
              style: AppText.bodyS(ar, T.textOnFocusSecondary),
            ),
          ]),
        ),
        const SizedBox(height: T.s400),
        if (role != null && role.isNotEmpty)
          Text(StaffRole.label(role, ar), style: AppText.helper(ar)),
      ]),
    );
  }
}
