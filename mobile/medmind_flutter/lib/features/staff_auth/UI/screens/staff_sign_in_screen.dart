import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/config/app_config.dart';
import '../../../../core/l10n/l10n.dart';
import '../../../../core/network/api_exception.dart';
import '../../../../core/session/session_kind.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/widgets/ambient_scaffold.dart';
import '../../../../core/widgets/app_button.dart';
import '../../../../core/widgets/app_text_field.dart';
import '../../../../core/widgets/kit.dart';
import '../../../../core/widgets/status_banner.dart';
import '../../state/staff_auth_bloc.dart';
import '../../state/staff_auth_event.dart';
import '../../state/staff_auth_state.dart';
import 'staff_forgot_password_screen.dart';
import 'staff_invitation_screen.dart';
import 'staff_mfa_screen.dart';

/// ST-01. Professional sign-in: organisation code, e-mail, password.
class StaffSignInScreen extends StatefulWidget {
  const StaffSignInScreen({super.key});
  @override
  State<StaffSignInScreen> createState() => _State();
}

class _State extends State<StaffSignInScreen> {
  final _tenant = TextEditingController();
  final _email = TextEditingController();
  final _password = TextEditingController();
  String? _tenantError, _emailError, _passwordError;
  bool _pushedMfa = false;

  /// Preview builds only: which portal the demo sign-in opens.
  String _demoRole = StaffRole.doctor;

  @override
  void initState() {
    super.initState();
    if (AppConfig.demoLogin) {
      _tenant.text = 'demo-clinic';
      _email.text = 'demo@medmind.app';
      _password.text = 'demo-preview';
    }
  }

  @override
  void dispose() {
    _tenant.dispose();
    _email.dispose();
    _password.dispose();
    super.dispose();
  }

  void _submit() {
    // Preview build (--dart-define=DEMO_LOGIN=true): any credentials work and
    // the picked role decides the portal. StaffAuthRepository answers locally.
    if (AppConfig.demoLogin) {
      FocusScope.of(context).unfocus();
      context.read<StaffAuthBloc>().add(StaffSignInSubmitted(
            tenantCode: _tenant.text.trim(),
            email: _email.text.trim(),
            password: _password.text,
            demoRole: _demoRole,
          ));
      return;
    }
    final tenant = _tenant.text.trim();
    final email = _email.text.trim();
    final password = _password.text;
    setState(() {
      _tenantError = tenant.isEmpty
          ? context.t('مطلوب', 'Required')
          : null;
      _emailError = email.contains('@')
          ? null
          : context.t('بريد إلكتروني غير صحيح', 'Enter a valid e-mail');
      _passwordError =
          password.isEmpty ? context.t('مطلوب', 'Required') : null;
    });
    if (_tenantError != null || _emailError != null || _passwordError != null) {
      return;
    }
    FocusScope.of(context).unfocus();
    context.read<StaffAuthBloc>().add(StaffSignInSubmitted(
          tenantCode: tenant,
          email: email,
          password: password,
        ));
  }

  IconData _demoIcon(String role) {
    switch (role) {
      case StaffRole.receptionist:
        return Icons.support_agent;
      case StaffRole.labStaff:
        return Icons.science_outlined;
      default:
        return Icons.medical_services_outlined;
    }
  }

  String _message(ApiException e) {
    switch (e.code) {
      case 'INVALID_CREDENTIALS':
        return context.t('البريد الإلكتروني أو كلمة المرور غير صحيحة.',
            'The e-mail or password is incorrect.');
      case 'PROVIDER_NOT_FOUND':
        return context.t('كود المؤسسة غير معروف. راجع الكود مع مسؤول الحساب.',
            'That organisation code is not known. Check it with your administrator.');
      case 'STAFF_TENANT_MISMATCH':
        return context.t('هذا الحساب لا يتبع هذه المؤسسة.',
            'This account does not belong to that organisation.');
      case 'LOGIN_TEMPORARILY_LOCKED':
        return context.t('تم إيقاف الدخول مؤقتًا بعد محاولات كثيرة. حاول بعد ١٥ دقيقة.',
            'Sign-in is locked for a while after too many attempts. Try again in 15 minutes.');
      case 'NETWORK':
        return context.t('تعذّر الوصول إلى الخادم.', 'Cannot reach the server.');
      case 'TIMEOUT':
        return context.t('انتهت مهلة الطلب.', 'The request timed out.');
      default:
        return e.message.isEmpty
            ? context.t('تعذّر تسجيل الدخول.', 'Could not sign in.')
            : e.message;
    }
  }

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return BlocConsumer<StaffAuthBloc, StaffAuthState>(
      listenWhen: (p, c) => p.status != c.status,
      listener: (context, state) {
        final needsCode = state.status == StaffAuthStatus.mfaRequired ||
            state.status == StaffAuthStatus.enrollmentRequired;
        if (needsCode && !_pushedMfa) {
          _pushedMfa = true;
          Navigator.of(context)
              .push(MaterialPageRoute(builder: (_) => const StaffMfaScreen()))
              .then((_) => _pushedMfa = false);
        }
      },
      builder: (context, state) {
        return AmbientScaffold(
          title: context.t('دخول الطاقم الطبي', 'Professional sign in'),
          bottom: Column(children: [
            AppButton(
              label: context.t('تسجيل الدخول', 'Sign in'),
              loading: state.busy,
              onPressed: state.busy ? null : _submit,
            ),
            const SizedBox(height: T.s300),
            TextButton(
              onPressed: () => Navigator.of(context).push(
                  MaterialPageRoute(builder: (_) => const StaffInvitationScreen())),
              child: Text(context.t('معي دعوة للانضمام', 'I have an invitation'),
                  style: AppText.labelM(ar, T.forest700)),
            ),
          ]),
          body: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            const SizedBox(height: T.s200),
            Text(
              context.t(
                  'لأطباء ومقدمي الخدمة المسجّلين على MedMind. الدخول بكود المؤسسة وبريد العمل.',
                  'For doctors and staff registered on MedMind. Sign in with your organisation code and work e-mail.'),
              style: AppText.bodyS(ar),
            ),
            const SizedBox(height: T.s500),
            if (state.error != null) ...[
              StatusBanner(
                kind: state.error!.isNetwork || state.error!.isServerError
                    ? BannerKind.warning
                    : BannerKind.error,
                title: _message(state.error!),
                body: state.error!.isServerError && state.error!.requestId != null
                    ? context.tr('request.id',
                        {'id': state.error!.requestId ?? ''})
                    : null,
              ),
              const SizedBox(height: T.s400),
            ],
            if (AppConfig.demoLogin) ...[
              StatusBanner(
                kind: BannerKind.info,
                title: context.t('دخول تجريبي (معاينة)',
                    'Demo sign-in (preview)'),
                body: context.t(
                    'النسخة دي بتدخل من غير خادم: أي بيانات مقبولة. اختار الدور اللي عايز تفتح بوابته. كل اللي هتشوفه بيانات تجريبية.',
                    'This build signs in without a server: any credentials work. Pick the portal you want to open. Everything you see is demo data.'),
              ),
              const SizedBox(height: T.s400),
              Text(context.t('البوابة', 'Portal'),
                  style: AppText.labelM(ar, T.textSecondary)),
              const SizedBox(height: T.s200),
              Wrap(
                spacing: T.s200,
                runSpacing: T.s200,
                children: [
                  for (final role in const [
                    StaffRole.doctor,
                    StaffRole.receptionist,
                    StaffRole.labStaff,
                  ])
                    Pill(
                      StaffRole.label(role, ar),
                      selected: _demoRole == role,
                      icon: _demoIcon(role),
                      onTap: () => setState(() => _demoRole = role),
                    ),
                ],
              ),
              const SizedBox(height: T.s400),
            ],
            AppTextField(
              controller: _tenant,
              label: context.t('كود المؤسسة', 'Organisation code'),
              helper: context.t('من مسؤول الحساب في مقدم الخدمة.',
                  'From your provider administrator.'),
              errorText: _tenantError,
              mono: true,
              textInputAction: TextInputAction.next,
            ),
            const SizedBox(height: T.s400),
            AppTextField(
              controller: _email,
              label: context.t('بريد العمل', 'Work e-mail'),
              errorText: _emailError,
              keyboardType: TextInputType.emailAddress,
              textInputAction: TextInputAction.next,
              autofillHints: const [AutofillHints.email],
            ),
            const SizedBox(height: T.s400),
            AppTextField(
              controller: _password,
              label: context.t('كلمة المرور', 'Password'),
              errorText: _passwordError,
              obscure: true,
              textInputAction: TextInputAction.done,
              onSubmitted: _submit,
              autofillHints: const [AutofillHints.password],
            ),
            const SizedBox(height: T.s300),
            Align(
              alignment: AlignmentDirectional.centerStart,
              child: TextButton(
                onPressed: () => Navigator.of(context).push(MaterialPageRoute(
                    builder: (_) => const StaffForgotPasswordScreen())),
                child: Text(context.t('نسيت كلمة المرور؟', 'Forgot password?'),
                    style: AppText.labelM(ar, T.forest700)),
              ),
            ),
          ]),
        );
      },
    );
  }
}
