import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/widgets/ambient_scaffold.dart';
import '../../../../core/widgets/app_button.dart';
import '../../../../core/widgets/app_text_field.dart';
import '../../../../core/widgets/password_strength.dart';
import '../../../../core/widgets/status_banner.dart';
import '../../../shell/UI/screens/about_screen.dart';
import '../../state/auth_bloc.dart';
import '../../state/auth_event.dart';
import '../../state/auth_state.dart';
import '../widgets/validators.dart';
import 'new_to_medmind_screen.dart';
import 'verify_screen.dart';

/// P-02 (+ error state). Activation of an EXISTING patient record: the
/// backend always answers 202, so we always go on to the code screen.
class ActivateScreen extends StatefulWidget {
  const ActivateScreen({super.key});

  @override
  State<ActivateScreen> createState() => _ActivateScreenState();
}

class _ActivateScreenState extends State<ActivateScreen> {
  final _nid = TextEditingController();
  final _phone = TextEditingController();
  final _pw = TextEditingController();
  bool _agree = false;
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
    _nid.dispose();
    _phone.dispose();
    _pw.dispose();
    super.dispose();
  }

  String? _e(String? Function(String?) v, String text) {
    if (!_submitted) return null;
    final k = v(text);
    return k == null ? null : context.tr(k);
  }

  String get _phoneClean =>
      Validators.normalizeDigits(_phone.text).replaceAll(RegExp(r'[\s\-]'), '');

  bool get _valid =>
      Validators.nationalId(_nid.text) == null &&
      Validators.phone(_phone.text) == null &&
      Validators.newPassword(_pw.text) == null &&
      _agree;

  void _submit() {
    setState(() => _submitted = true);
    if (!_valid) return;
    FocusScope.of(context).unfocus();
    context.read<AuthBloc>().add(RegisterSubmitted(
        Validators.normalizeDigits(_nid.text), _phoneClean, _pw.text));
  }

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return BlocConsumer<AuthBloc, AuthState>(
      listenWhen: (p, c) => c.signal == AuthSignal.registerAccepted,
      listener: (context, state) {
        if (ModalRoute.of(context)?.isCurrent != true) return;
        Navigator.of(context).push(MaterialPageRoute(
          builder: (_) => VerifyScreen(
            nationalId: Validators.normalizeDigits(_nid.text),
            phone: _phoneClean,
            password: _pw.text,
          ),
        ));
      },
      builder: (context, state) {
        final err = state.error;
        final delivery = err?.code == 'VERIFICATION_DELIVERY_UNAVAILABLE';
        final busy = state.busy;
        return AmbientScaffold(
          title: context.tr('activate.title'),
          bottom: delivery
              ? AppButton(
                  label: context.tr('retry'),
                  icon: Icons.refresh,
                  loading: busy,
                  onPressed: _submit)
              : null,
          body: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              const SizedBox(height: T.s200),
              if (delivery)
                StatusBanner(
                    kind: BannerKind.error,
                    title: context.tr('err.delivery.title'),
                    body: context.tr('err.delivery.body'))
              else if (err != null && err.code != 'CONTACT_NOT_VERIFIED')
                StatusBanner(
                    kind: BannerKind.error,
                    title: context.tr('err.generic'),
                    body: err.isNetwork
                        ? context.tr(err.code == 'TIMEOUT'
                            ? 'err.timeout'
                            : 'err.network')
                        : null)
              else
                StatusBanner(
                    kind: BannerKind.info,
                    title: context.tr('activate.info.title'),
                    body: context.tr('activate.info.body')),
              const SizedBox(height: T.s400),
              AppTextField(
                controller: _nid,
                label: context.tr('nid'),
                required: true,
                mono: true,
                digitsOnly: true,
                maxLength: 14,
                keyboardType: TextInputType.number,
                textInputAction: TextInputAction.next,
                errorText: _e(Validators.nationalId, _nid.text),
                onChanged: (_) => setState(() {}),
                enabled: !busy,
              ),
              const SizedBox(height: T.s400),
              AppTextField(
                controller: _phone,
                label: context.tr('activate.phone'),
                required: true,
                mono: true,
                keyboardType: TextInputType.phone,
                maxLength: 30,
                textInputAction: TextInputAction.next,
                errorText: _e(Validators.phone, _phone.text),
                onChanged: (_) => setState(() {}),
                enabled: !busy,
              ),
              const SizedBox(height: T.s400),
              AppTextField(
                controller: _pw,
                label: context.tr('password'),
                required: true,
                obscure: true,
                helper: context.tr('err.pw.short'),
                textInputAction: TextInputAction.done,
                errorText: _e(Validators.newPassword, _pw.text),
                onChanged: (_) => setState(() {}),
                onSubmitted: _submit,
                enabled: !busy,
              ),
              const SizedBox(height: T.s200),
              PasswordStrengthBar(password: _pw.text),
              const SizedBox(height: T.s400),
              Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  SizedBox(
                    width: 44,
                    height: 44,
                    child: Checkbox(
                      value: _agree,
                      activeColor: T.forest700,
                      shape: RoundedRectangleBorder(
                          borderRadius: BorderRadius.circular(6)),
                      onChanged: busy
                          ? null
                          : (v) => setState(() => _agree = v ?? false),
                    ),
                  ),
                  Expanded(
                    child: Padding(
                      padding: const EdgeInsets.only(top: 10),
                      child: Text.rich(
                        TextSpan(style: AppText.bodyS(ar), children: [
                          TextSpan(text: context.tr('activate.terms.pre')),
                          _link(context, 'activate.terms'),
                          TextSpan(text: context.tr('activate.terms.and')),
                          _link(context, 'activate.privacy'),
                        ]),
                      ),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: T.s300),
              AppButton(
                label: context.tr('continue'),
                loading: busy,
                onPressed: _agree ? _submit : null,
              ),
              Center(
                child: TextButton(
                  onPressed: busy
                      ? null
                      : () => Navigator.of(context).push(MaterialPageRoute(
                          builder: (_) => const NewToMedMindScreen())),
                  child: Text(context.tr('activate.never'),
                      style: AppText.labelM(ar, T.forest700)),
                ),
              ),
            ],
          ),
        );
      },
    );
  }

  InlineSpan _link(BuildContext context, String key) => WidgetSpan(
        alignment: PlaceholderAlignment.baseline,
        baseline: TextBaseline.alphabetic,
        child: GestureDetector(
          onTap: () => Navigator.of(context)
              .push(MaterialPageRoute(builder: (_) => const AboutScreen())),
          child: Text(context.tr(key),
              style: AppText.bodyS(context.isAr, T.forest700).copyWith(
                  decoration: TextDecoration.underline)),
        ),
      );
}
