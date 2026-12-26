import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/widgets/ambient_scaffold.dart';
import '../../../../core/widgets/app_button.dart';
import '../../../../core/widgets/app_text_field.dart';
import '../../../../core/widgets/focus_panel.dart';
import '../../../../core/widgets/resend_countdown.dart';
import '../../../../core/widgets/status_banner.dart';
import '../../state/auth_bloc.dart';
import '../../state/auth_event.dart';
import '../../state/auth_state.dart';
import '../widgets/validators.dart';
import 'reset_password_screen.dart';

/// P-05 and P-05-sent. The request always answers the same (202), so the
/// "sent" copy never confirms that an account exists.
class ForgotPasswordScreen extends StatefulWidget {
  const ForgotPasswordScreen({super.key});

  @override
  State<ForgotPasswordScreen> createState() => _ForgotPasswordScreenState();
}

class _ForgotPasswordScreenState extends State<ForgotPasswordScreen> {
  final _nid = TextEditingController();
  bool _sent = false;
  String? _nidErr;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) context.read<AuthBloc>().add(const ErrorDismissed());
    });
  }

  @override
  void dispose() {
    _nid.dispose();
    super.dispose();
  }

  String get _id => Validators.normalizeDigits(_nid.text);

  void _send() {
    final k = Validators.nationalId(_nid.text);
    setState(() => _nidErr = k == null ? null : context.tr(k));
    if (k != null) return;
    FocusScope.of(context).unfocus();
    context.read<AuthBloc>().add(PasswordResetRequested(_id));
  }

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return BlocConsumer<AuthBloc, AuthState>(
      listenWhen: (p, c) => c.signal == AuthSignal.resetRequested,
      listener: (context, state) {
        if (ModalRoute.of(context)?.isCurrent != true) return;
        setState(() => _sent = true);
      },
      builder: (context, state) {
        final busy = state.busy;
        final err = state.error;
        if (_sent) {
          return AmbientScaffold(
            title: context.tr('forgot.title'),
            bottom: AppButton(
              label: context.tr('forgot.enter'),
              onPressed: () => Navigator.of(context).push(MaterialPageRoute(
                  builder: (_) => ResetPasswordScreen(nationalId: _id))),
            ),
            body: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                const SizedBox(height: T.s500),
                FocusPanel(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const Icon(Icons.send_outlined,
                          color: T.terra300, size: 24),
                      const SizedBox(height: T.s300),
                      Text(context.tr('forgot.sent.title'),
                          style: AppText.titlePage(ar, T.textOnFocusPrimary)),
                      const SizedBox(height: T.s200),
                      Text(context.tr('forgot.sent.body'),
                          style:
                              AppText.bodyS(ar, T.textOnFocusSecondary)),
                    ],
                  ),
                ),
                const SizedBox(height: T.s300),
                Center(
                  child: Wrap(
                    crossAxisAlignment: WrapCrossAlignment.center,
                    children: [
                      Text(context.tr('forgot.nocode'),
                          style: AppText.helper(ar)),
                      SizedBox(
                        width: 200,
                        child: ResendCountdown(
                          onResend: () async => context
                              .read<AuthBloc>()
                              .add(PasswordResetRequested(_id)),
                        ),
                      ),
                    ],
                  ),
                ),
              ],
            ),
          );
        }
        return AmbientScaffold(
          title: context.tr('forgot.title'),
          body: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              const SizedBox(height: T.s200),
              Text(context.tr('forgot.body'), style: AppText.bodyS(ar)),
              const SizedBox(height: T.s400),
              if (err != null) ...[
                StatusBanner(
                    kind: BannerKind.error,
                    title: err.isNetwork
                        ? context.tr(err.code == 'TIMEOUT'
                            ? 'err.timeout'
                            : 'err.network')
                        : context.tr('err.generic')),
                const SizedBox(height: T.s400),
              ],
              AppTextField(
                controller: _nid,
                label: context.tr('nid'),
                mono: true,
                digitsOnly: true,
                maxLength: 14,
                keyboardType: TextInputType.number,
                errorText: _nidErr,
                enabled: !busy,
                textInputAction: TextInputAction.done,
                onSubmitted: _send,
              ),
              const SizedBox(height: T.s400),
              AppButton(
                  label: context.tr('forgot.send'),
                  loading: busy,
                  onPressed: _send),
            ],
          ),
        );
      },
    );
  }
}
