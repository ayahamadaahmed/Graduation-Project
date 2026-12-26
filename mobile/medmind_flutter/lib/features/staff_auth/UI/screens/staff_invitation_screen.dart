import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/session/session_kind.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/widgets/ambient_scaffold.dart';
import '../../../../core/widgets/app_button.dart';
import '../../../../core/widgets/app_text_field.dart';
import '../../../../core/widgets/focus_panel.dart';
import '../../../../core/widgets/kit.dart';
import '../../../../core/widgets/status_banner.dart';
import '../../state/staff_auth_bloc.dart';
import '../../state/staff_auth_event.dart';
import '../../state/staff_auth_state.dart';

/// ST-04. Accept an invitation: the link carries the token, the person picks
/// a password (12 characters minimum) and then signs in normally.
class StaffInvitationScreen extends StatefulWidget {
  const StaffInvitationScreen({super.key, this.token});
  final String? token;
  @override
  State<StaffInvitationScreen> createState() => _State();
}

class _State extends State<StaffInvitationScreen> {
  late final _token = TextEditingController(text: widget.token ?? '');
  final _password = TextEditingController();
  final _confirm = TextEditingController();
  String? _tokenError, _passwordError, _confirmError;

  @override
  void dispose() {
    _token.dispose();
    _password.dispose();
    _confirm.dispose();
    super.dispose();
  }

  void _submit() {
    final token = _token.text.trim();
    final password = _password.text;
    setState(() {
      _tokenError = token.isEmpty ? context.t('مطلوب', 'Required') : null;
      _passwordError = password.length < 12
          ? context.t('١٢ حرفًا على الأقل', 'At least 12 characters')
          : null;
      _confirmError = _confirm.text == password
          ? null
          : context.t('كلمتا المرور غير متطابقتين', 'Passwords do not match');
    });
    if (_tokenError != null || _passwordError != null || _confirmError != null) {
      return;
    }
    FocusScope.of(context).unfocus();
    context
        .read<StaffAuthBloc>()
        .add(StaffInvitationSubmitted(token: token, password: password));
  }

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return BlocBuilder<StaffAuthBloc, StaffAuthState>(builder: (context, state) {
      if (state.invitation != null) {
        final r = state.invitation!;
        return AmbientScaffold(
          title: context.t('تم تفعيل الحساب', 'Account activated'),
          bottom: AppButton(
            label: context.t('المتابعة لتسجيل الدخول', 'Continue to sign in'),
            onPressed: () => Navigator.of(context).pop(),
          ),
          body: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            const SizedBox(height: T.s300),
            FocusPanel(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                const Icon(Icons.verified_user_outlined, color: T.terra300, size: 28),
                const SizedBox(height: T.s300),
                Text(context.t('حسابك جاهز', 'Your account is ready'),
                    style: AppText.titleSection(ar, T.textOnFocusPrimary)),
                const SizedBox(height: T.s200),
                Text(
                  context.t(
                      'الدور: {role}. سجّل الدخول بكود المؤسسة وبريدك وكلمة المرور التي اخترتها.',
                      'Role: {role}. Sign in with your organisation code, e-mail and the password you just set.'),
                  style: AppText.bodyS(ar, T.textOnFocusSecondary),
                ),
              ]),
            ),
            const SizedBox(height: T.s400),
            AppCard(
              child: Column(children: [
                KvRow(context.t('الدور', 'Role'), StaffRole.label(r.role, ar)),
                const Divider(height: T.s600, color: T.borderSubtle),
                KvRow(context.t('معرّف العضوية', 'Membership'), r.membershipId, mono: true),
              ]),
            ),
          ]),
        );
      }
      final error = state.error;
      return AmbientScaffold(
        title: context.t('قبول الدعوة', 'Accept invitation'),
        bottom: Column(children: [
          AppButton(
            label: context.t('تفعيل الحساب', 'Activate account'),
            loading: state.busy,
            onPressed: state.busy ? null : _submit,
          ),
        ]),
        body: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          const SizedBox(height: T.s200),
          Text(
            context.t(
                'افتح رابط الدعوة من بريدك أو الصق رمز الدعوة هنا، ثم اختر كلمة مرور.',
                'Open the invitation link from your e-mail, or paste the invitation token here, then choose a password.'),
            style: AppText.bodyS(ar),
          ),
          const SizedBox(height: T.s400),
          if (error != null) ...[
            StatusBanner(
              kind: BannerKind.error,
              title: error.code == 'INVITATION_INVALID'
                  ? context.t('الدعوة غير صالحة أو استُخدمت من قبل.',
                      'This invitation is not valid or was already used.')
                  : (error.code == 'NETWORK'
                      ? context.t('تعذّر الوصول إلى الخادم.', 'Cannot reach the server.')
                      : error.message),
            ),
            const SizedBox(height: T.s400),
          ],
          AppTextField(
            controller: _token,
            label: context.t('رمز الدعوة', 'Invitation token'),
            errorText: _tokenError,
            mono: true,
          ),
          const SizedBox(height: T.s400),
          AppTextField(
            controller: _password,
            label: context.t('كلمة المرور الجديدة', 'New password'),
            helper: context.t('١٢ حرفًا على الأقل.', 'At least 12 characters.'),
            errorText: _passwordError,
            obscure: true,
          ),
          const SizedBox(height: T.s400),
          AppTextField(
            controller: _confirm,
            label: context.t('تأكيد كلمة المرور', 'Confirm password'),
            errorText: _confirmError,
            obscure: true,
            textInputAction: TextInputAction.done,
            onSubmitted: _submit,
          ),
        ]),
      );
    });
  }
}
