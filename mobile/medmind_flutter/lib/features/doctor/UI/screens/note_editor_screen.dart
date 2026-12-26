import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/network/api_exception.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/widgets/app_button.dart';
import '../../../../core/widgets/app_text_field.dart';
import '../../../../core/widgets/kit.dart';
import '../../../../core/widgets/status_banner.dart';
import '../../data/doctor_models.dart';
import '../../data/doctor_repository.dart';
import '../widgets/doctor_fields.dart';

/// D-08. Write a clinical note and sign it. Signing happens in the same call
/// (the create route takes a sign flag), and a note can be signed later from
/// the notes list.
class NoteEditorScreen extends StatefulWidget {
  const NoteEditorScreen({super.key, required this.patient, this.encounterId});
  final PatientRef patient;
  final String? encounterId;
  @override
  State<NoteEditorScreen> createState() => _State();
}

class _State extends State<NoteEditorScreen> {
  late final _encounter = TextEditingController(text: widget.encounterId ?? '');
  final _title = TextEditingController();
  final _text = TextEditingController();
  String _type = 'progress';
  bool _sign = false;
  bool _busy = false;
  ApiException? _error;

  static const _types = ['progress', 'consultation', 'soap', 'discharge', 'addendum'];

  @override
  void dispose() {
    _encounter.dispose();
    _title.dispose();
    _text.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    final encounter = _encounter.text.trim();
    if (encounter.isEmpty || _text.text.trim().isEmpty) {
      setState(() => _error = ApiException(
          code: 'LOCAL_REQUIRED',
          message: context.t('رقم الزيارة ونص الملاحظة مطلوبان.',
              'The encounter id and the note text are both required.')));
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await context.read<DoctorRepository>().createNote(
            patientId: widget.patient.id,
            encounterId: encounter,
            noteType: _type,
            title: _title.text,
            text: _text.text,
            sign: _sign,
          );
      if (!mounted) return;
      Navigator.of(context).pop(true);
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _busy = false;
        _error = ApiException.from(e);
      });
    }
  }

  String _typeLabel(String t, bool ar) {
    switch (t) {
      case 'progress':
        return ar ? 'ملاحظة متابعة' : 'Progress note';
      case 'consultation':
        return ar ? 'استشارة' : 'Consultation';
      case 'soap':
        return 'SOAP';
      case 'discharge':
        return ar ? 'ملاحظة خروج' : 'Discharge';
      default:
        return ar ? 'إضافة' : 'Addendum';
    }
  }

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return PageFrame(
      bottom: BottomBar(
        child: AppButton(
          label: _sign
              ? context.t('حفظ وتوقيع', 'Save and sign')
              : context.t('حفظ الملاحظة', 'Save note'),
          loading: _busy,
          onPressed: _busy ? null : _save,
        ),
      ),
      child: Column(children: [
        AppTopBar(title: context.t('ملاحظة جديدة', 'New note')),
        Expanded(
          child: ListView(padding: screenPad, children: [
            const SizedBox(height: T.s300),
            Text(widget.patient.name, style: AppText.heading(ar)),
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
            AppTextField(
              controller: _encounter,
              label: context.t('رقم الزيارة (Encounter)', 'Encounter id'),
              helper: context.t('من شاشة الزيارة أو الموعد.', 'From the visit or the appointment.'),
              mono: true,
            ),
            const SizedBox(height: T.s400),
            DoctorChoice<String>(
              label: context.t('نوع الملاحظة', 'Note type'),
              values: _types,
              labels: _types.map((t) => _typeLabel(t, ar)).toList(),
              selected: _type,
              onChanged: (v) => setState(() => _type = v),
            ),
            const SizedBox(height: T.s400),
            AppTextField(controller: _title, label: context.t('عنوان (اختياري)', 'Title (optional)')),
            const SizedBox(height: T.s400),
            DoctorTextArea(
              controller: _text,
              label: context.t('نص الملاحظة', 'Note text'),
              helper: context.t('حتى ٢٠٠٠٠ حرف.', 'Up to 20,000 characters.'),
              minLines: 6,
            ),
            const SizedBox(height: T.s400),
            Row(children: [
              Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(context.t('توقيع فوري', 'Sign now'), style: AppText.labelM(ar)),
                  const SizedBox(height: 2),
                  Text(
                      context.t('الملاحظة غير الموقعة تبقى مسوّدة.',
                          'An unsigned note stays a draft.'),
                      style: AppText.helper(ar)),
                ]),
              ),
              AppSwitch(value: _sign, onChanged: (v) => setState(() => _sign = v)),
            ]),
            const SizedBox(height: T.s600),
          ]),
        ),
      ]),
    );
  }
}
