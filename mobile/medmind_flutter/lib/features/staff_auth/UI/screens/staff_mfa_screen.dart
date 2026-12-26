import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/util/fmt.dart';
import '../../../../core/widgets/ambient_scaffold.dart';
import '../../../../core/widgets/app_button.dart';
import '../../../../core/widgets/kit.dart';
import '../../../../core/widgets/otp_input.dart';
import '../../../../core/widgets/status_banner.dart';
import '../../state/staff_auth_bloc.dart';
import '../../state/staff_auth_event.dart';
import '../../state/staff_auth_state.dart';

/// ST-02 (two-step verification) and ST-03 (TOTP enrolment) in one flow: the
/// bloc decides which one the account needs.
class StaffMfaScreen extends StatelessWidget {
  const StaffMfaScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final state = context.watch<StaffAuthBloc>().state;
    if (state.status == StaffAuthStatus.enrollmentRequired) {
      return const _Enroll();
    }
    return const _Verify();
  }
}

class _Verify extends StatefulWidget {
  const _Verify();
  @override
  State<_Verify> createState() => _VerifyState();
}

class _VerifyState extends State<_Verify> {
  final _code = TextEditingController();

  @override
  void dispose() {
    _code.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return BlocBuilder<StaffAuthBloc, StaffAuthState>(builder: (context, state) {
      final error = state.error;
      final badCode = error != null &&
          (error.code == 'CODE_INVALID' || error.code == 'MFA_INVALID');
      return AmbientScaffold(
        title: context.t('التحقق بخطوتين', 'Two-step verification'),
        bottom: Column(children: [
          AppButton(
            label: context.t('تأكيد', 'Confirm'),
            loading: state.busy,
            onPressed: state.busy || _code.text.length != 6
                ? null
                : () => context
                    .read<StaffAuthBloc>()
                    .add(StaffMfaSubmitted(_code.text)),
          ),
          const SizedBox(height: T.s300),
          TextButton(
            onPressed: () {
              context.read<StaffAuthBloc>().add(const StaffMfaCancelled());
              Navigator.of(context).pop();
            },
            child: Text(context.t('استخدام حساب آخر', 'Use another account'),
                style: AppText.labelM(ar, T.forest700)),
          ),
        ]),
        body: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          const SizedBox(height: T.s200),
          Text(
            context.t(
                'أدخل الرمز المكوّن من ٦ أرقام من تطبيق المصادقة المرتبط بحسابك.',
                'Enter the 6-digit code from the authenticator app linked to your account.'),
            style: AppText.bodyS(ar),
          ),
          const SizedBox(height: T.s500),
          if (error != null) ...[
            StatusBanner(
              kind: badCode ? BannerKind.error : BannerKind.warning,
              title: badCode
                  ? context.t('الرمز غير صحيح أو انتهت صلاحيته.',
                      'The code is wrong or has expired.')
                  : (error.code == 'NETWORK'
                      ? context.t('تعذّر الوصول إلى الخادم.', 'Cannot reach the server.')
                      : error.message),
            ),
            const SizedBox(height: T.s400),
          ],
          OtpInput(controller: _code, error: badCode, enabled: !state.busy),
        ]),
      );
    });
  }
}

class _Enroll extends StatefulWidget {
  const _Enroll();
  @override
  State<_Enroll> createState() => _EnrollState();
}

class _EnrollState extends State<_Enroll> {
  final _code = TextEditingController();
  bool _asked = false;

  @override
  void initState() {
    super.initState();
    if (!_asked) {
      _asked = true;
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) {
          context.read<StaffAuthBloc>().add(const StaffTotpEnrollRequested());
        }
      });
    }
  }

  @override
  void dispose() {
    _code.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return BlocListener<StaffAuthBloc, StaffAuthState>(
      listenWhen: (p, c) => p.status != c.status,
      listener: (context, state) {
        if (state.status == StaffAuthStatus.mfaRequired) {
          Navigator.of(context).pushReplacement(
              MaterialPageRoute(builder: (_) => const StaffMfaScreen()));
        }
      },
      child: BlocBuilder<StaffAuthBloc, StaffAuthState>(builder: (context, state) {
        final enrollment = state.enrollment;
        final error = state.error;
        return AmbientScaffold(
          title: context.t('تفعيل التحقق بخطوتين', 'Set up two-step verification'),
          bottom: AppButton(
            label: context.t('تأكيد الرمز', 'Confirm code'),
            loading: state.busy,
            onPressed: enrollment == null || _code.text.length != 6
                ? null
                : () => context
                    .read<StaffAuthBloc>()
                    .add(StaffTotpConfirmed(_code.text)),
          ),
          body: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            const SizedBox(height: T.s200),
            Text(
              context.t(
                  'حسابك يحتاج تطبيق مصادقة. أضف الحساب في التطبيق ثم أدخل الرمز الظاهر.',
                  'Your account needs an authenticator app. Add the account there, then enter the code it shows.'),
              style: AppText.bodyS(ar),
            ),
            const SizedBox(height: T.s400),
            if (error != null) ...[
              StatusBanner(
                kind: BannerKind.warning,
                title: error.code == 'NETWORK'
                    ? context.t('تعذّر الوصول إلى الخادم.', 'Cannot reach the server.')
                    : error.message,
              ),
              const SizedBox(height: T.s400),
            ],
            if (enrollment == null)
              const SkeletonList(count: 2)
            else ...[
              AppCard(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(context.t('المفتاح', 'Secret'), style: AppText.labelS(ar)),
                  const SizedBox(height: T.s200),
                  Directionality(
                    textDirection: TextDirection.ltr,
                    child: Text(enrollment.secret,
                        style: AppText.value().copyWith(letterSpacing: 1.2)),
                  ),
                  const SizedBox(height: T.s300),
                  TextButton(
                    onPressed: () {
                      Fmt.copy(enrollment.secret);
                      toast(context, context.t('تم النسخ', 'Copied'));
                    },
                    child: Text(context.t('نسخ المفتاح', 'Copy secret'),
                        style: AppText.labelM(ar, T.forest700)),
                  ),
                ]),
              ),
              const SizedBox(height: T.s400),
              Text(context.t('ثم أدخل الرمز المكوّن من ٦ أرقام:', 'Then enter the 6-digit code:'),
                  style: AppText.labelM(ar)),
              const SizedBox(height: T.s300),
              OtpInput(controller: _code, enabled: !state.busy),
            ],
          ]),
        );
      }),
    );
  }
}
