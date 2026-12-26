import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/config/app_config.dart';
import '../../../../core/l10n/l10n.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/widgets/ambient_scaffold.dart';
import '../../../../core/widgets/app_button.dart';
import '../../../../core/widgets/app_text_field.dart';
import '../../../../core/widgets/status_banner.dart';
import '../../../../core/widgets/wordmark.dart';
import '../../../staff_auth/UI/screens/staff_sign_in_screen.dart';
import '../../state/auth_bloc.dart';
import '../../state/auth_event.dart';
import '../../state/auth_state.dart';
import '../widgets/validators.dart';
import 'activate_screen.dart';
import 'forgot_password_screen.dart';
import 'new_to_medmind_screen.dart';
import 'verify_screen.dart';

/// P-01 (+ -loading, -error, -locked states).
class SignInScreen extends StatefulWidget {
  const SignInScreen({super.key});

  @override
  State<SignInScreen> createState() => _SignInScreenState();
}

class _SignInScreenState extends State<SignInScreen> {
  final _nid = TextEditingController();
  final _pw = TextEditingController();
  String? _nidError;
  String? _pwError;

  @override
  void initState() {
    super.initState();
    if (AppConfig.demoLogin) {
      // Preview build: the fields come pre-filled so the demo opens with one
      // tap, and any value typed over them is accepted too.
      _nid.text = '29604121201234';
      _pw.text = 'demo-preview';
    }
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) context.read<AuthBloc>().add(const ErrorDismissed());
    });
  }

  @override
  void dispose() {
    _nid.dispose();
    _pw.dispose();
    super.dispose();
  }

  void _submit() {
    // Preview build (--dart-define=DEMO_LOGIN=true): any national ID and any
    // password start the demo session. AuthRepository answers locally, so
    // nothing is sent to a server.
    if (AppConfig.demoLogin) {
      final id = Validators.normalizeDigits(_nid.text.trim());
      FocusScope.of(context).unfocus();
      context.read<AuthBloc>().add(LoginSubmitted(
            id.isEmpty ? '29604121201234' : id,
            _pw.text.isEmpty ? 'demo-preview' : _pw.text,
          ));
      return;
    }
    final n = Validators.nationalId(_nid.text);
    final p = Validators.required(_pw.text);
    setState(() {
      _nidError = vt(n);
      _pwError = vt(p);
    });
    if (n != null || p != null) return;
    FocusScope.of(context).unfocus();
    context.read<AuthBloc>().add(
        LoginSubmitted(Validators.normalizeDigits(_nid.text), _pw.text));
  }

  String? vt(String? k) => k == null ? null : context.tr(k);

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return BlocConsumer<AuthBloc, AuthState>(
      listenWhen: (p, c) =>
          c.error?.code == 'CONTACT_NOT_VERIFIED' &&
          !identical(p.error, c.error),
      listener: (context, state) {
        if (ModalRoute.of(context)?.isCurrent != true) return;
        // Phone not verified yet: go to the code screen.
        Navigator.of(context).push(MaterialPageRoute(
          builder: (_) => VerifyScreen(
            nationalId: Validators.normalizeDigits(_nid.text),
            password: _pw.text,
          ),
        ));
      },
      builder: (context, state) {
        final err = state.error;
        final busy = state.busy;
        final locked = err?.code == 'LOGIN_TEMPORARILY_LOCKED';
        final invalid = err?.code == 'INVALID_CREDENTIALS';
        final other = err != null &&
            !locked &&
            !invalid &&
            err.code != 'CONTACT_NOT_VERIFIED';
        return AmbientScaffold(
          showBack: Navigator.of(context).canPop(),
          bottom: Center(
            child: TextButton(
              onPressed: () => Navigator.of(context).push(MaterialPageRoute(
                  builder: (_) => const StaffSignInScreen())),
              child: Text(context.tr('signin.pro'),
                  style: AppText.labelM(ar, T.forest700)),
            ),
          ),
          body: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              const SizedBox(height: T.s200),
              const Align(
                  alignment: AlignmentDirectional.centerStart,
                  child: Wordmark(size: 26)),
              const SizedBox(height: T.s300),
              Text(context.tr('signin.title'), style: AppText.displayM(ar)),
              if (err == null) ...[
                const SizedBox(height: T.s200),
                Text(context.tr('signin.sub'), style: AppText.bodyS(ar)),
              ],
              const SizedBox(height: T.s400),
              if (invalid)
                StatusBanner(
                    kind: BannerKind.error,
                    title: context.tr('err.invalid.title'),
                    body: context.tr('err.invalid.body')),
              if (locked)
                StatusBanner(
                    kind: BannerKind.error,
                    title: context.tr('err.locked.title'),
                    body: context.tr('err.locked.body')),
              if (other)
                StatusBanner(
                    kind: BannerKind.error,
                    title: context.tr('err.generic'),
                    body: err.isNetwork
                        ? context.tr(err.code == 'TIMEOUT'
                            ? 'err.timeout'
                            : 'err.network')
                        : (err.message.isEmpty ? null : err.message)),
              if (invalid || locked || other) const SizedBox(height: T.s400),
              if (AppConfig.demoLogin) ...[
                StatusBanner(
                  kind: BannerKind.info,
                  title: context.t('دخول تجريبي (معاينة)',
                      'Demo sign-in (preview)'),
                  body: context.t(
                      'النسخة دي بتدخل من غير خادم: أي رقم قومي وأي كلمة مرور. كل اللي هتشوفه بيانات تجريبية.',
                      'This build signs in without a server: any national ID and any password. Everything you see is demo data.'),
                ),
                const SizedBox(height: T.s400),
              ],
              AppTextField(
                controller: _nid,
                label: context.tr('nid'),
                helper: context.tr('nid.helper'),
                errorText: _nidError,
                mono: true,
                digitsOnly: true,
                maxLength: 14,
                keyboardType: TextInputType.number,
                textInputAction: TextInputAction.next,
                enabled: !busy,
                autofillHints: const [AutofillHints.username],
                onChanged: (_) {
                  if (_nidError != null) setState(() => _nidError = null);
                },
              ),
              const SizedBox(height: T.s400),
              AppTextField(
                controller: _pw,
                label: context.tr('password'),
                obscure: true,
                errorText: _pwError ??
                    (invalid ? context.tr('err.invalid.field') : null),
                textInputAction: TextInputAction.done,
                onSubmitted: _submit,
                enabled: !busy,
                autofillHints: const [AutofillHints.password],
                onChanged: (_) {
                  if (_pwError != null) setState(() => _pwError = null);
                },
              ),
              Align(
                alignment: AlignmentDirectional.centerStart,
                child: TextButton(
                  onPressed: busy
                      ? null
                      : () => Navigator.of(context).push(MaterialPageRoute(
                          builder: (_) => const ForgotPasswordScreen())),
                  child: Text(context.tr('forgot'),
                      style: AppText.labelM(ar, T.forest700)),
                ),
              ),
              const SizedBox(height: T.s200),
              AppButton(
                label: busy
                    ? context.tr('signin.submitting')
                    : context.tr('signin.title'),
                loading: busy,
                onPressed: locked ? null : _submit,
              ),
              const SizedBox(height: T.s300),
              Center(
                child: Wrap(
                  alignment: WrapAlignment.center,
                  crossAxisAlignment: WrapCrossAlignment.center,
                  children: [
                    Text(context.tr('signin.activate.pre'),
                        style: AppText.bodyS(ar)),
                    GestureDetector(
                      onTap: busy
                          ? null
                          : () => Navigator.of(context).push(MaterialPageRoute(
                              builder: (_) => const ActivateScreen())),
                      child: Padding(
                        padding: const EdgeInsets.symmetric(vertical: 10),
                        child: Text(context.tr('signin.activate.link'),
                            style: AppText.labelM(ar, T.forest700)),
                      ),
                    ),
                  ],
                ),
              ),
              Center(
                child: TextButton(
                  onPressed: busy
                      ? null
                      : () => Navigator.of(context).push(MaterialPageRoute(
                          builder: (_) => const NewToMedMindScreen())),
                  child: Text(context.tr('signin.new'),
                      style: AppText.bodyS(ar, T.forest700)),
                ),
              ),
            ],
          ),
        );
      },
    );
  }
}
