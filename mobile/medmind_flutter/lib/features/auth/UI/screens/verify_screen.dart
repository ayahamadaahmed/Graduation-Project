import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/widgets/ambient_scaffold.dart';
import '../../../../core/widgets/app_button.dart';
import '../../../../core/widgets/app_text_field.dart';
import '../../../../core/widgets/otp_input.dart';
import '../../../../core/widgets/resend_countdown.dart';
import '../../state/auth_bloc.dart';
import '../../state/auth_event.dart';
import '../../state/auth_state.dart';
import '../widgets/validators.dart';
import 'account_ready_screen.dart';

/// P-03 (+ invalid, expired). POST /patient-auth/verify needs national ID,
/// 6-digit code AND the password. The API does not tell "invalid" from
/// "expired" and returns no attempts counter, so we show one honest message.
class VerifyScreen extends StatefulWidget {
  const VerifyScreen({
    super.key,
    required this.nationalId,
    required this.password,
    this.phone,
  });

  final String nationalId;
  final String password;

  /// Known only when we came from activation (needed to resend).
  final String? phone;

  @override
  State<VerifyScreen> createState() => _VerifyScreenState();
}

class _VerifyScreenState extends State<VerifyScreen> {
  final _code = TextEditingController();
  late final _pw = TextEditingController(text: widget.password);
  bool _pwEmpty = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) context.read<AuthBloc>().add(const ErrorDismissed());
    });
  }

  @override
  void dispose() {
    _code.dispose();
    _pw.dispose();
    super.dispose();
  }

  void _submit() {
    final codeOk = Validators.code(_code.text) == null;
    final pwOk = _pw.text.isNotEmpty;
    setState(() => _pwEmpty = !pwOk);
    if (!codeOk || !pwOk) return;
    FocusScope.of(context).unfocus();
    context.read<AuthBloc>().add(VerifySubmitted(
        widget.nationalId, Validators.normalizeDigits(_code.text), _pw.text));
  }

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return BlocConsumer<AuthBloc, AuthState>(
      listenWhen: (p, c) => c.signal == AuthSignal.verified,
      listener: (context, state) {
        Navigator.of(context).pushReplacement(MaterialPageRoute(
          builder: (_) => AccountReadyScreen(
              nationalId: widget.nationalId, password: _pw.text),
        ));
      },
      builder: (context, state) {
        final err = state.error;
        final busy = state.busy;
        final badCode = err?.code == 'CODE_INVALID';
        return AmbientScaffold(
          title: context.tr('verify.title'),
          body: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              const SizedBox(height: T.s200),
              Text(context.tr('verify.body'), style: AppText.bodyS(ar)),
              const SizedBox(height: T.s500),
              OtpInput(
                controller: _code,
                error: badCode,
                enabled: !busy,
                onChanged: () => setState(() {}),
              ),
              if (badCode)
                Padding(
                  padding: const EdgeInsets.only(top: T.s200),
                  child: Row(children: [
                    const Icon(Icons.error_outline, size: 15, color: T.error),
                    const SizedBox(width: 6),
                    Expanded(
                        child: Text(context.tr('err.code.invalid'),
                            style: AppText.helper(ar, T.error))),
                  ]),
                )
              else if (err != null)
                Padding(
                  padding: const EdgeInsets.only(top: T.s200),
                  child: Text(
                      err.isNetwork
                          ? context.tr(err.code == 'TIMEOUT'
                              ? 'err.timeout'
                              : 'err.network')
                          : (err.message.isEmpty
                              ? context.tr('err.generic')
                              : err.message),
                      style: AppText.helper(ar, T.error)),
                ),
              const SizedBox(height: T.s400),
              if (widget.phone != null)
                ResendCountdown(onResend: () async {
                  context.read<AuthBloc>().add(RegisterSubmitted(
                      widget.nationalId, widget.phone!, widget.password));
                }),
              const SizedBox(height: T.s400),
              AppTextField(
                controller: _pw,
                label: context.tr('verify.reenter'),
                helper: context.tr('verify.reenter.helper'),
                errorText: _pwEmpty ? context.tr('err.required') : null,
                obscure: true,
                enabled: !busy,
                textInputAction: TextInputAction.done,
                onSubmitted: _submit,
              ),
              const SizedBox(height: T.s400),
              AppButton(
                label: context.tr('confirm'),
                loading: busy,
                onPressed: _code.text.length == 6 ? _submit : null,
              ),
            ],
          ),
        );
      },
    );
  }
}
