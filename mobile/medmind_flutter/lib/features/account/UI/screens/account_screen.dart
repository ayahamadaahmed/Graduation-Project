import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/util/fmt.dart';
import '../../../../core/widgets/kit.dart';
import '../../../auth/state/auth_bloc.dart';
import '../../../auth/state/auth_event.dart';
import 'account_pages.dart';
import 'account_settings.dart';

/// P-36 Account.
class AccountScreen extends StatelessWidget {
  const AccountScreen({super.key});
  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final p = context.watch<AuthBloc>().state.patient;
    final name = (ar ? (p?.displayName ?? p?.displayNameEn) : (p?.displayNameEn ?? p?.displayName)) ?? '';
    final verified = p?.identityState == 'identity_verified';
    return PageFrame(
      child: ListView(padding: screenPad, children: [
        const SizedBox(height: T.s400),
        Row(children: [
          Avatar(Fmt.initials(name, ar), size: 64),
          const SizedBox(width: T.s300),
          Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(name, style: AppText.titleSection(ar)),
            const SizedBox(height: 4),
            Directionality(textDirection: TextDirection.ltr, child: Text(p?.maskedNationalId ?? '', style: AppText.unit())),
            const SizedBox(height: T.s200),
            StatusPill(verified ? context.t('الهوية موثّقة', 'Identity verified') : context.t('الهوية غير موثّقة', 'Identity not verified'), tone: verified ? Tone.success : Tone.warning, icon: verified ? Icons.verified_user_outlined : Icons.info_outline),
          ])),
        ]),
        SectionTitle(context.t('الحساب', 'Account')),
        ListGroup(children: [
          NavRow(title: context.t('توثيق الهوية', 'Identity verification'), icon: Icons.verified_user_outlined, onTap: () => pushIn(context, const IdentityScreen())),
          NavRow(title: context.t('وسائل التواصل', 'Contact details'), icon: Icons.alternate_email, onTap: () => pushIn(context, const ContactsScreen())),
          NavRow(title: context.t('التنبيهات', 'Notification preferences'), icon: Icons.notifications_none, onTap: () => pushIn(context, const NotificationPrefsScreen())),
          NavRow(title: context.t('جهات اتصال الطوارئ', 'Emergency contacts'), icon: Icons.contact_phone_outlined, onTap: () => pushIn(context, const EmergencyContactsScreen())),
        ]),
        SectionTitle(context.t('الخصوصية والبيانات', 'Privacy and data')),
        ListGroup(children: [
          NavRow(title: context.t('الموافقات', 'Consents'), icon: Icons.fact_check_outlined, onTap: () => pushIn(context, const ConsentsScreen())),
          NavRow(title: context.t('من يمكنه رؤية بياناتي', 'Who can see my data'), icon: Icons.share_outlined, onTap: () => pushIn(context, const AccessGrantsScreen())),
          NavRow(title: context.t('بياناتي', 'My data'), icon: Icons.download_outlined, onTap: () => pushIn(context, const MyDataScreen())),
        ]),
        SectionTitle(context.t('التطبيق', 'App')),
        ListGroup(children: [
          NavRow(title: context.t('الإعدادات', 'Settings'), icon: Icons.settings_outlined, onTap: () => pushIn(context, const AppSettingsScreen())),
          NavRow(
            title: context.t('تسجيل الخروج', 'Sign out'), icon: Icons.logout, chevron: false,
            onTap: () async {
              final ok = await confirmDialog(context, destructive: true, title: context.t('تسجيل الخروج؟', 'Sign out?'), body: context.t('ستحتاج إلى تسجيل الدخول مرة أخرى للوصول إلى سجلاتك.', 'You will need to sign in again to see your records.'), confirm: context.t('تسجيل الخروج', 'Sign out'), cancel: context.t('إلغاء', 'Cancel'));
              if (ok && context.mounted) context.read<AuthBloc>().add(const LogoutRequested());
            },
          ),
        ]),
        const SizedBox(height: T.s800),
      ]),
    );
  }
}
