import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/widgets/ambient_scaffold.dart';
import '../../../../core/widgets/app_button.dart';
import '../../../../core/widgets/app_text_field.dart';
import '../../../../core/widgets/focus_panel.dart';
import '../../../../core/widgets/otp_input.dart';
import '../../../../core/widgets/status_banner.dart';
import '../../state/auth_bloc.dart';
import '../../state/auth_event.dart';
import '../../state/auth_state.dart';
import '../widgets/validators.dart';

/// P-06 (+ error) and P-06-done. POST /patient-auth/password-reset/confirm.
class ResetPasswordScreen extends StatefulWidget {
  const ResetPasswordScreen({super.key, required this.nationalId});
  final String nationalId;

  @override
  State<ResetPasswordScreen> createState() => _ResetPasswordScreenState();
}

class _ResetPasswordScreenState extends State<ResetPasswordScreen> {
  final _code = TextEditingController();
  final _pw = TextEditingController();
  final _pw2 = TextEditingController();
  late final _nid = TextEditingController(text: widget.nationalId);
  bool _done = false;
  bool _submitted = false;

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
    _pw2.dispose();
    _nid.dispose();
    super.dispose();
  }

  String? get _pwErr => !_submitted
      ? null
      : (Validators.newPassword(_pw.text) == null
          ? null
          : context.tr('err.pw.short'));
  String? get _pw2Err => !_submitted || _pw2.text == _pw.text
      ? null
      : context.tr('err.pw.match');

  void _save() {
    setState(() => _submitted = true);
    if (Validators.code(_code.text) != null ||
        Validators.newPassword(_pw.text) != null ||
        _pw.text != _pw2.text) {
      return;
    }
    FocusScope.of(context).unfocus();
    context.read<AuthBloc>().add(PasswordResetConfirmed(widget.nationalId,
        Validators.normalizeDigits(_code.text), _pw.text));
  }

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return BlocConsumer<AuthBloc, AuthState>(
      listenWhen: (p, c) => c.signal == AuthSignal.resetDone,
      listener: (context, state) => setState(() => _done = true),
      builder: (context, state) {
        final busy = state.busy;
        final err = state.error;
        if (_done) {
          return AmbientScaffold(
            showBack: false,
            bottom: AppButton(
              label: context.tr('signin.title'),
              onPressed: () =>
                  Navigator.of(context).popUntil((r) => r.isFirst),
            ),
            body: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                const SizedBox(height: T.s500),
                FocusPanel(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const Icon(Icons.check, color: T.terra300, size: 26),
                      const SizedBox(height: T.s300),
                      Text(context.tr('reset.done.title'),
                          style: AppText.titlePage(ar, T.textOnFocusPrimary)),
                      const SizedBox(height: T.s200),
                      Text(context.tr('reset.done.body'),
                          style: AppText.bodyS(ar, T.textOnFocusSecondary)),
                    ],
                  ),
                ),
              ],
            ),
          );
        }
        return AmbientScaffold(
          title: context.tr('reset.title'),
          body: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              const SizedBox(height: T.s200),
              if (err != null) ...[
                StatusBanner(
                    kind: BannerKind.error,
                    title: err.code == 'CODE_INVALID'
                        ? context.tr('err.code.invalid')
                        : (err.isNetwork
                            ? context.tr(err.code == 'TIMEOUT'
                                ? 'err.timeout'
                                : 'err.network')
                            : (err.message.isEmpty
                                ? context.tr('err.generic')
                                : err.message))),
                const SizedBox(height: T.s400),
              ],
              AppTextField(
                  controller: _nid,
                  label: context.tr('nid'),
                  mono: true,
                  readOnly: true),
              const SizedBox(height: T.s400),
              Text(context.tr('reset.code'), style: AppText.labelM(ar)),
              const SizedBox(height: 6),
              OtpInput(
                  controller: _code,
                  enabled: !busy,
                  error: err?.code == 'CODE_INVALID',
                  onChanged: () => setState(() {})),
              const SizedBox(height: T.s400),
              AppTextField(
                controller: _pw,
                label: context.tr('reset.new'),
                helper: context.tr('err.pw.short'),
                errorText: _pwErr,
                obscure: true,
                enabled: !busy,
                onChanged: (_) => setState(() {}),
              ),
              const SizedBox(height: T.s400),
              AppTextField(
                controller: _pw2,
                label: context.tr('reset.confirm'),
                errorText: _pw2Err,
                obscure: true,
                enabled: !busy,
                textInputAction: TextInputAction.done,
                onSubmitted: _save,
                onChanged: (_) => setState(() {}),
              ),
              const SizedBox(height: T.s500),
              AppButton(
                  label: context.tr('reset.save'),
                  loading: busy,
                  onPressed: _save),
            ],
          ),
        );
      },
    );
  }
}
