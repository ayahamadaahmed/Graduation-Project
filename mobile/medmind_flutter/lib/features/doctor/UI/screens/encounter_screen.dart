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
import '../widgets/doctor_kit.dart';
import 'notes_screen.dart';
import 'soap_screen.dart';

/// D-09. The encounter workspace: vitals, diagnoses, medication orders and
/// treatment plans, all keyed by the encounter the backend opened for this
/// visit. Everything here is a real endpoint.
class EncounterScreen extends StatefulWidget {
  const EncounterScreen({
    super.key,
    required this.patientId,
    required this.patientName,
    this.appointmentId,
  });

  final String patientId;
  final String patientName;
  final String? appointmentId;

  @override
  State<EncounterScreen> createState() => _State();
}

class _State extends State<EncounterScreen> {
  late final _appointment =
      TextEditingController(text: widget.appointmentId ?? '');
  EncounterInfo? _encounter;
  bool _busy = false;
  int _refresh = 0;
  ApiException? _error;

  @override
  void dispose() {
    _appointment.dispose();
    super.dispose();
  }

  Future<void> _open() async {
    final appointmentId = _appointment.text.trim();
    if (appointmentId.isEmpty) {
      setState(() => _error = ApiException(
          code: 'LOCAL_REQUIRED',
          message: context.t('رقم الموعد مطلوب لبدء زيارة.',
              'The appointment id is needed to open an encounter.')));
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final e = await context.read<DoctorRepository>().openEncounter(
            patientId: widget.patientId,
            appointmentId: appointmentId,
          );
      if (!mounted) return;
      setState(() {
        _encounter = e;
        _busy = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _busy = false;
        _error = ApiException.from(e);
      });
    }
  }


  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final repo = context.read<DoctorRepository>();
    final e = _encounter;
    return PageFrame(
      child: Column(children: [
        AppTopBar(title: context.t('زيارة', 'Encounter')),
        Expanded(
          child: ListView(padding: screenPad, children: [
            const SizedBox(height: T.s300),
            Text(widget.patientName, style: AppText.titleSection(ar)),
            const SizedBox(height: T.s200),
            if (_error != null) ...[
              StatusBanner(
                kind: BannerKind.warning,
                title: _error!.code == 'NETWORK'
                    ? context.t('تعذّر الوصول إلى الخادم.', 'Cannot reach the server.')
                    : _error!.message,
              ),
              const SizedBox(height: T.s400),
            ],
            if (e == null) ...[
              Text(
                context.t(
                    'كل ما يُكتب في الزيارة يرتبط بـ Encounter. ابدأ الزيارة من موعد المريض.',
                    'Everything written during the visit is tied to an encounter. Start one from the patient appointment.'),
                style: AppText.bodyS(ar),
              ),
              const SizedBox(height: T.s400),
              AppTextField(
                controller: _appointment,
                label: context.t('رقم الموعد', 'Appointment id'),
                helper: context.t('يُملأ تلقائيًا عند الدخول من الموعد.',
                    'Filled in automatically when you come from the appointment.'),
                mono: true,
              ),
              const SizedBox(height: T.s300),
              AppButton(
                label: context.t('بدء الزيارة', 'Start encounter'),
                loading: _busy,
                onPressed: _busy ? null : _open,
              ),
            ] else ...[
              AppCard(
                child: Column(children: [
                  Row(children: [
                    Expanded(
                        child: Text(context.t('الزيارة مفتوحة', 'Encounter open'),
                            style: AppText.heading(ar))),
                    doctorStatusPill(context, e.status),
                  ]),
                  const SizedBox(height: T.s200),
                  KvRow(context.t('رقم الزيارة', 'Encounter'), e.id, mono: true),
                  KvRow(context.t('النوع', 'Type'), e.type),
                  KvRow(context.t('البداية', 'Started'), e.startedAt),
                ]),
              ),
              const SizedBox(height: T.s300),
              Row(children: [
                Expanded(
                  child: AppButton(
                    label: context.t('ملاحظات', 'Notes'),
                    kind: AppButtonKind.secondary,
                    onPressed: () => pushIn(
                        context,
                        NotesScreen(
                          patient: PatientRef(
                              id: widget.patientId, code: '', name: widget.patientName),
                          encounterId: e.id,
                        )),
                  ),
                ),
                const SizedBox(width: T.s300),
                Expanded(
                  child: AppButton(
                    label: context.t('مراجعة SOAP', 'SOAP review'),
                    kind: AppButtonKind.secondary,
                    onPressed: () => pushIn(
                        context,
                        SoapScreen(
                          patientId: widget.patientId,
                          encounterId: e.id,
                          patientName: widget.patientName,
                        )),
                  ),
                ),
              ]),
              const SizedBox(height: T.s600),
              _EntrySection(
                title: context.t('العلامات الحيوية', 'Vitals'),
                refresh: _refresh,
                emptyText: context.t('لا قياسات بعد', 'No measurements yet'),
                load: () => repo.vitals(widget.patientId),
                form: (context, done) =>
                    _VitalForm(encounterId: e.id, patientId: widget.patientId, onSaved: done),
              ),
              _EntrySection(
                title: context.t('التشخيصات', 'Diagnoses'),
                refresh: _refresh,
                emptyText: context.t('لا تشخيصات في هذه الزيارة', 'No diagnoses in this visit'),
                load: () => repo.diagnoses(widget.patientId),
                form: (context, done) =>
                    _DiagnosisForm(encounterId: e.id, patientId: widget.patientId, onSaved: done),
              ),
              _EntrySection(
                title: context.t('أوامر الدواء', 'Medication orders'),
                refresh: _refresh,
                emptyText: context.t('لا أوامر دواء', 'No medication orders'),
                load: () => repo.medicationOrders(widget.patientId),
                form: (context, done) =>
                    _MedicationForm(encounterId: e.id, patientId: widget.patientId, onSaved: done),
              ),
              _EntrySection(
                title: context.t('الخطة العلاجية', 'Treatment plans'),
                refresh: _refresh,
                emptyText: context.t('لا خطة بعد', 'No plan yet'),
                load: () => repo.treatmentPlans(widget.patientId),
                form: (context, done) =>
                    _PlanForm(encounterId: e.id, patientId: widget.patientId, onSaved: done),
              ),
              const SizedBox(height: T.s600),
            ],
          ]),
        ),
      ]),
    );
  }
}

/// One list + one add form. Reloads when the parent bumps [refresh].
class _EntrySection extends StatefulWidget {
  const _EntrySection({
    required this.title,
    required this.load,
    required this.form,
    required this.refresh,
    required this.emptyText,
  });

  final String title;
  final Future<List<Map<String, dynamic>>> Function() load;
  final Widget Function(BuildContext, Future<void> Function()) form;
  final int refresh;
  final String emptyText;

  @override
  State<_EntrySection> createState() => _EntrySectionState();
}

class _EntrySectionState extends State<_EntrySection> {
  List<Map<String, dynamic>>? _items;
  ApiException? _error;
  bool _open = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void didUpdateWidget(covariant _EntrySection old) {
    super.didUpdateWidget(old);
    if (old.refresh != widget.refresh) _load();
  }

  Future<void> _load() async {
    try {
      final items = await widget.load();
      if (!mounted) return;
      setState(() {
        _items = items;
        _error = null;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() => _error = ApiException.from(e));
    }
  }

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final items = _items;
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Row(children: [
        Expanded(child: SectionTitle(widget.title)),
        TextButton(
          onPressed: () => setState(() => _open = !_open),
          child: Text(
              _open ? context.t('إغلاق', 'Close') : context.t('إضافة', 'Add'),
              style: AppText.labelM(ar, T.forest700)),
        ),
      ]),
      if (_error != null)
        Padding(
          padding: const EdgeInsets.only(bottom: T.s200),
          child: Text(
              _error!.code == 'NETWORK'
                  ? context.t('تعذّر تحميل القائمة.', 'Could not load the list.')
                  : _error!.message,
              style: AppText.helper(ar)),
        ),
      if (_open) ...[
        widget.form(context, () async {
          setState(() => _open = false);
          await _load();
        }),
        const SizedBox(height: T.s300),
      ],
      if (items == null)
        const SkeletonList(count: 1)
      else if (items.isEmpty)
        Padding(
          padding: const EdgeInsets.only(bottom: T.s300),
          child: Text(widget.emptyText, style: AppText.helper(ar)),
        )
      else
        for (final entry in items) EntryCard(entry: entry),
    ]);
  }
}

class _FormShell extends StatelessWidget {
  const _FormShell({required this.children, required this.onSubmit, required this.busy});
  final List<Widget> children;
  final VoidCallback onSubmit;
  final bool busy;

  @override
  Widget build(BuildContext context) {
    return AppCard(
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        ...children,
        const SizedBox(height: T.s300),
        AppButton(
          label: context.t('حفظ', 'Save'),
          loading: busy,
          onPressed: busy ? null : onSubmit,
        ),
      ]),
    );
  }
}

class _VitalForm extends StatefulWidget {
  const _VitalForm({required this.encounterId, required this.patientId, required this.onSaved});
  final String encounterId, patientId;
  final Future<void> Function() onSaved;
  @override
  State<_VitalForm> createState() => _VitalFormState();
}

class _VitalFormState extends State<_VitalForm> {
  static const _types = [
    'heart_rate',
    'systolic_bp',
    'diastolic_bp',
    'respiratory_rate',
    'temperature',
    'spo2',
    'weight',
    'height',
    'bmi',
    'blood_glucose',
  ];
  String _type = 'heart_rate';
  final _value = TextEditingController();
  final _unit = TextEditingController(text: 'bpm');
  bool _busy = false;
  ApiException? _error;

  @override
  void dispose() {
    _value.dispose();
    _unit.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await context.read<DoctorRepository>().addVital(
            patientId: widget.patientId,
            encounterId: widget.encounterId,
            observationType: _type,
            value: _value.text.trim(),
            unit: _unit.text.trim(),
          );
      if (!mounted) return;
      await widget.onSaved();
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _busy = false;
        _error = ApiException.from(e);
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    return _FormShell(busy: _busy, onSubmit: _save, children: [
      if (_error != null) ...[
        StatusBanner(kind: BannerKind.warning, title: _error!.message),
        const SizedBox(height: T.s300),
      ],
      DoctorChoice<String>(
        label: context.t('القياس', 'Measurement'),
        values: _types,
        labels: _types,
        selected: _type,
        onChanged: (v) => setState(() => _type = v),
      ),
      const SizedBox(height: T.s300),
      AppTextField(controller: _value, label: context.t('القيمة', 'Value')),
      const SizedBox(height: T.s300),
      AppTextField(controller: _unit, label: context.t('الوحدة', 'Unit'), mono: true),
    ]);
  }
}

class _DiagnosisForm extends StatefulWidget {
  const _DiagnosisForm({required this.encounterId, required this.patientId, required this.onSaved});
  final String encounterId, patientId;
  final Future<void> Function() onSaved;
  @override
  State<_DiagnosisForm> createState() => _DiagnosisFormState();
}

class _DiagnosisFormState extends State<_DiagnosisForm> {
  final _code = TextEditingController();
  final _desc = TextEditingController();
  bool _busy = false;
  ApiException? _error;

  @override
  void dispose() {
    _code.dispose();
    _desc.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await context.read<DoctorRepository>().addDiagnosis(
            patientId: widget.patientId,
            encounterId: widget.encounterId,
            code: _code.text.trim(),
            description: _desc.text.trim(),
          );
      if (!mounted) return;
      await widget.onSaved();
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _busy = false;
        _error = ApiException.from(e);
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    return _FormShell(busy: _busy, onSubmit: _save, children: [
      if (_error != null) ...[
        StatusBanner(kind: BannerKind.warning, title: _error!.message),
        const SizedBox(height: T.s300),
      ],
      AppTextField(
          controller: _code,
          label: context.t('كود التشخيص (ICD-10)', 'Diagnosis code (ICD-10)'),
          mono: true),
      const SizedBox(height: T.s300),
      AppTextField(controller: _desc, label: context.t('الوصف', 'Description')),
    ]);
  }
}

class _MedicationForm extends StatefulWidget {
  const _MedicationForm({required this.encounterId, required this.patientId, required this.onSaved});
  final String encounterId, patientId;
  final Future<void> Function() onSaved;
  @override
  State<_MedicationForm> createState() => _MedicationFormState();
}

class _MedicationFormState extends State<_MedicationForm> {
  final _name = TextEditingController();
  final _dose = TextEditingController();
  final _frequency = TextEditingController();
  bool _busy = false;
  ApiException? _error;

  @override
  void dispose() {
    _name.dispose();
    _dose.dispose();
    _frequency.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await context.read<DoctorRepository>().addMedicationOrder(
            patientId: widget.patientId,
            encounterId: widget.encounterId,
            name: _name.text.trim(),
            dose: _dose.text,
            frequency: _frequency.text,
          );
      if (!mounted) return;
      await widget.onSaved();
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _busy = false;
        _error = ApiException.from(e);
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    return _FormShell(busy: _busy, onSubmit: _save, children: [
      if (_error != null) ...[
        StatusBanner(kind: BannerKind.warning, title: _error!.message),
        const SizedBox(height: T.s300),
      ],
      AppTextField(controller: _name, label: context.t('الدواء', 'Medication')),
      const SizedBox(height: T.s300),
      AppTextField(controller: _dose, label: context.t('الجرعة', 'Dose')),
      const SizedBox(height: T.s300),
      AppTextField(controller: _frequency, label: context.t('التكرار', 'Frequency')),
    ]);
  }
}

class _PlanForm extends StatefulWidget {
  const _PlanForm({required this.encounterId, required this.patientId, required this.onSaved});
  final String encounterId, patientId;
  final Future<void> Function() onSaved;
  @override
  State<_PlanForm> createState() => _PlanFormState();
}

class _PlanFormState extends State<_PlanForm> {
  final _title = TextEditingController();
  final _text = TextEditingController();
  bool _busy = false;
  ApiException? _error;

  @override
  void dispose() {
    _title.dispose();
    _text.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await context.read<DoctorRepository>().addTreatmentPlan(
            patientId: widget.patientId,
            encounterId: widget.encounterId,
            title: _title.text.trim(),
            planText: _text.text.trim(),
          );
      if (!mounted) return;
      await widget.onSaved();
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _busy = false;
        _error = ApiException.from(e);
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    return _FormShell(busy: _busy, onSubmit: _save, children: [
      if (_error != null) ...[
        StatusBanner(kind: BannerKind.warning, title: _error!.message),
        const SizedBox(height: T.s300),
      ],
      AppTextField(controller: _title, label: context.t('عنوان الخطة', 'Plan title')),
      const SizedBox(height: T.s300),
      DoctorTextArea(
          controller: _text, label: context.t('نص الخطة', 'Plan text'), minLines: 4),
    ]);
  }
}
