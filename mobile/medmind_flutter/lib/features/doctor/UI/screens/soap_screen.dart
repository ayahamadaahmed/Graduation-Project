import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/network/api_exception.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/widgets/app_button.dart';
import '../../../../core/widgets/kit.dart';
import '../../../../core/widgets/status_banner.dart';
import '../../data/doctor_repository.dart';
import '../widgets/doctor_fields.dart';

/// D-10. Consultation and SOAP review. The transcript step is optional; the
/// generate step is the AI draft (it can be unavailable on a local backend),
/// and nothing is written back to the record until it is submitted.
class SoapScreen extends StatefulWidget {
  const SoapScreen({
    super.key,
    required this.patientId,
    required this.encounterId,
    required this.patientName,
  });
  final String patientId, encounterId, patientName;
  @override
  State<SoapScreen> createState() => _State();
}

class _State extends State<SoapScreen> {
  String? _consultationId;
  String? _draftId;
  final _s = TextEditingController();
  final _o = TextEditingController();
  final _a = TextEditingController();
  final _p = TextEditingController();
  bool _busy = false;
  bool _submitted = false;
  ApiException? _error;

  @override
  void dispose() {
    _s.dispose();
    _o.dispose();
    _a.dispose();
    _p.dispose();
    super.dispose();
  }

  Future<void> _run(Future<void> Function() work) async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await work();
    } catch (e) {
      if (!mounted) return;
      setState(() => _error = ApiException.from(e));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _openConsultation() => _run(() async {
        final repo = context.read<DoctorRepository>();
        final c = await repo.openConsultation(
            patientId: widget.patientId, encounterId: widget.encounterId);
        if (!mounted) return;
        setState(() => _consultationId = c['id']?.toString());
      });

  Future<void> _generate() => _run(() async {
        final id = _consultationId;
        if (id == null) return;
        final draft =
            await context.read<DoctorRepository>().generateSoap(id);
        if (!mounted) return;
        setState(() {
          _draftId = draft['id']?.toString();
          _s.text = draft['subjective']?.toString() ?? '';
          _o.text = draft['objective']?.toString() ?? '';
          _a.text = draft['assessment']?.toString() ?? '';
          _p.text = draft['plan']?.toString() ?? '';
        });
      });

  Future<void> _submit() => _run(() async {
        final id = _draftId;
        if (id == null) return;
        await context.read<DoctorRepository>().submitSoap(id);
        if (!mounted) return;
        setState(() => _submitted = true);
      });

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return PageFrame(
      child: Column(children: [
        AppTopBar(title: context.t('الاستشارة و SOAP', 'Consultation and SOAP')),
        Expanded(
          child: ListView(padding: screenPad, children: [
            const SizedBox(height: T.s300),
            Text(widget.patientName, style: AppText.titleSection(ar)),
            const SizedBox(height: T.s200),
            Text(
              context.t(
                  'افتح استشارة على هذه الزيارة، ثم اطلب مسوّدة SOAP من النص، وراجعها قبل الإرسال.',
                  'Open a consultation on this encounter, ask for a SOAP draft, then review it before submitting.'),
              style: AppText.bodyS(ar),
            ),
            const SizedBox(height: T.s400),
            if (_error != null) ...[
              StatusBanner(
                kind: BannerKind.warning,
                title: _error!.code == 'NETWORK'
                    ? context.t('تعذّر الوصول إلى الخادم.', 'Cannot reach the server.')
                    : _error!.message,
              ),
              const SizedBox(height: T.s400),
            ],
            if (_submitted)
              StatusBanner(
                kind: BannerKind.success,
                title: context.t('تم إرسال المسوّدة', 'Draft submitted'),
                body: context.t('تراجع الملاحظات السريرية للزيارة.',
                    'Check the clinical notes for this encounter.'),
              ),
            if (_consultationId == null)
              AppButton(
                label: context.t('فتح استشارة', 'Open consultation'),
                loading: _busy,
                onPressed: _busy ? null : _openConsultation,
              )
            else ...[
              AppCard(
                child: KvRow(context.t('الاستشارة', 'Consultation'), _consultationId!, mono: true),
              ),
              const SizedBox(height: T.s300),
              AppButton(
                label: context.t('توليد مسوّدة SOAP', 'Generate SOAP draft'),
                kind: AppButtonKind.secondary,
                loading: _busy,
                onPressed: _busy ? null : _generate,
              ),
              const SizedBox(height: T.s500),
              if (_draftId != null) ...[
                DoctorTextArea(controller: _s, label: 'S · Subjective', minLines: 3),
                const SizedBox(height: T.s300),
                DoctorTextArea(controller: _o, label: 'O · Objective', minLines: 3),
                const SizedBox(height: T.s300),
                DoctorTextArea(controller: _a, label: 'A · Assessment', minLines: 3),
                const SizedBox(height: T.s300),
                DoctorTextArea(controller: _p, label: 'P · Plan', minLines: 3),
                const SizedBox(height: T.s400),
                AppButton(
                  label: context.t('إرسال المسوّدة', 'Submit draft'),
                  loading: _busy,
                  onPressed: _busy || _submitted ? null : _submit,
                ),
              ],
            ],
            const SizedBox(height: T.s600),
          ]),
        ),
      ]),
    );
  }
}
