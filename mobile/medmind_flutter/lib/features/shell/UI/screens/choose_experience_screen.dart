import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/prefs/app_settings_cubit.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/widgets/ambient_scaffold.dart';
import '../../../../core/widgets/focus_panel.dart';
import '../../../staff_auth/UI/screens/staff_sign_in_screen.dart';

/// S-03. Patient continues to the patient sign-in; the professional card
/// opens the staff sign-in for the doctor app.
class ChooseExperienceScreen extends StatelessWidget {
  const ChooseExperienceScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return AmbientScaffold(
      bottom: Center(
        child: Text(context.tr('choose.later'), style: AppText.helper(ar)),
      ),
      body: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const SizedBox(height: T.s200),
          Text(context.tr('choose.title'), style: AppText.titlePage(ar)),
          const SizedBox(height: T.s400),
          GestureDetector(
            onTap: () async {
              await context.read<AppSettingsCubit>().completeOnboarding();
              if (context.mounted) {
                Navigator.of(context).popUntil((r) => r.isFirst);
              }
            },
            child: FocusPanel(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Icon(Icons.person_outline,
                      color: T.terra300, size: 26),
                  const SizedBox(height: T.s300),
                  Text(context.tr('choose.patient'),
                      style: AppText.titleSection(ar, T.textOnFocusPrimary)),
                  const SizedBox(height: T.s200),
                  Text(context.tr('choose.patient.body'),
                      style: AppText.bodyS(ar, T.textOnFocusSecondary)),
                ],
              ),
            ),
          ),
          const SizedBox(height: T.s300),
          GestureDetector(
            onTap: () => Navigator.of(context).push(MaterialPageRoute(
                builder: (_) => const StaffSignInScreen())),
            child: Container(
              padding: const EdgeInsets.all(T.s600),
              decoration: BoxDecoration(
                color: T.surface,
                borderRadius: BorderRadius.circular(T.rXl),
                boxShadow: T.elevation2,
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Icon(Icons.local_hospital_outlined,
                      color: T.forest700, size: 26),
                  const SizedBox(height: T.s300),
                  Text(context.tr('choose.pro'),
                      style: AppText.titleSection(ar)),
                  const SizedBox(height: T.s200),
                  Text(context.tr('choose.pro.body'),
                      style: AppText.bodyS(ar)),
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }
}
