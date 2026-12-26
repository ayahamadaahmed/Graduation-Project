import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/state/load_cubit.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/widgets/app_button.dart';
import '../../../../core/widgets/app_text_field.dart';
import '../../../../core/widgets/kit.dart';
import '../../../../core/widgets/status_banner.dart';
import '../../data/lab_models.dart';
import '../../data/lab_repository.dart';
import '../widgets/result_editor.dart';
import 'lab_report_screen.dart';

/// L-06 · result entry. Analyte rows are typed exactly as the analyser or the
/// report issued them: MedMind never pre-fills and never interprets a value.
class LabResultEntryScreen extends StatefulWidget {
  const LabResultEntryScreen({super.key, required this.bookingId});
  final String bookingId;
  @override
  State<LabResultEntryScreen> createState() => _LabResultEntryScreenState();
}

class _LabResultEntryScreenState extends State<LabResultEntryScreen> {
  final _comment = TextEditingController();
  final List<ResultRowFields> _rows = [ResultRowFields(), ResultRowFields()];
  List<RowError> _errors = const [];
  String? _error;
  bool _busy = false;

  @override
  void dispose() {
    _comment.dispose();
    for (final r in _rows) {
      r.dispose();
    }
    super.dispose();
  }

  void _addRow() {
    if (_rows.length >= resultLimits['rows']!) return;
    setState(() => _rows.add(ResultRowFields()));
  }

  void _removeRow(int i) {
    setState(() {
      if (_rows.length > 1) {
        _rows.removeAt(i).dispose();
      } else {
        _rows.first.test.clear();
        _rows.first.value.clear();
        _rows.first.unit.clear();
        _rows.first.range.clear();
        _rows.first.flag = '';
      }
      _errors = const [];
    });
  }

  Future<void> _save() async {
    final ar = context.isAr;
    final repo = context.read<LabRepository>();
    final rows = _rows.map((r) => r.toRow()).toList();
    final errors = LabRepository.validate(rows);
    if (errors.isNotEmpty) {
      setState(() {
        _errors = errors;
        _error = resultFormError(errors, ar);
      });
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    final r = await repo.saveDraft(widget.bookingId, rows: rows, comment: _comment.text);
    if (!mounted) return;
    if (!r.ok) {
      setState(() {
        _busy = false;
        _errors = r.errors;
        _error = labErrorText(r.error, ar);
      });
      return;
    }
    context.read<LoadCubit<LabSnapshot>>().load(silent: true);
    final id = r.report!.id;
    Navigator.of(context).pushReplacement(
        MaterialPageRoute(builder: (_) => LabReportScreen(reportId: id, savedDraft: true)));
  }

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return PageFrame(
      bottom: BottomBar(
        child: AppButton(
          label: context.t('حفظ المسودة', 'Save draft'),
          loading: _busy,
          onPressed: _busy ? null : _save,
        ),
      ),
      child: BlocBuilder<LoadCubit<LabSnapshot>, Load<LabSnapshot>>(
        builder: (context, load) {
          final s = load.data;
          final booking = s?.booking(widget.bookingId);
          if (s == null || booking == null) {
            return Column(children: [
              AppTopBar(title: context.t('إدخال النتائج', 'Enter results')),
              Expanded(
                child: EmptyState(
                  icon: Icons.error_outline,
                  title: context.t('الحجز غير متاح', 'Booking not available'),
                  body: context.t('هذا الحجز لا يخص معملك، أو الرابط غير صحيح.',
                      'This booking does not belong to your laboratory, or the link is wrong.'),
                ),
              ),
            ]);
          }
          final existing = s.activeResultFor(booking.id);
          final sp = booking.specimenStatus;
          final canEnter = existing == null &&
              (sp == SpecimenStatus.collected || sp == SpecimenStatus.inProgress);

          return Column(children: [
            AppTopBar(
              title: context.t('إدخال النتائج', 'Enter results'),
              subtitle: '${booking.testName} · ${booking.patientName} · ${booking.id}',
            ),
            Expanded(
              child: ListView(padding: screenPad, children: [
                if (existing != null)
                  StatusBanner(
                    kind: BannerKind.info,
                    title: context.t('توجد نتيجة لهذا الحجز بالفعل.',
                        'A result already exists for this booking.'),
                    body: '${existing.id} · ${labReportStatusLabel(existing.status, ar)}',
                  )
                else if (!canEnter)
                  StatusBanner(
                    kind: BannerKind.warning,
                    title: context.t('اسحب العينة قبل إدخال النتائج.',
                        'Collect the specimen before entering results.'),
                    body: specimenStatusLabel(sp, ar),
                  ),
                const SizedBox(height: T.s300),
                AppCard(
                  child: Column(children: [
                    KvBlock(context.t('المريض', 'Patient'),
                        '${booking.patientName} · ${booking.patientId}'),
                    KvBlock(context.t('التحليل', 'Test'), booking.testName),
                    KvBlock(context.t('الزيارة · العينة', 'Encounter · specimen'),
                        '${booking.encounter} · ${booking.specimen?.barcode ?? ''}',
                        mono: true),
                  ]),
                ),
                const SizedBox(height: T.s500),
                ResultEditor(
                  rows: _rows,
                  errors: _errors,
                  enabled: canEnter,
                  onAdd: _addRow,
                  onRemove: _removeRow,
                  onChanged: () {
                    if (_errors.isNotEmpty || _error != null) {
                      setState(() {
                        _errors = const [];
                        _error = null;
                      });
                    }
                  },
                ),
                const SizedBox(height: T.s400),
                AppTextField(
                  controller: _comment,
                  label: context.t('ملاحظة للمراجع (اختياري)', 'Comment for the reviewer (optional)'),
                  helper: context.t(
                      'أدخل القيم والوحدات والمديات والرموز كما صدرت تمامًا. لا يفسّر MedMind النتائج.',
                      'Enter values, units, ranges and flags exactly as issued. MedMind does not interpret results.'),
                  maxLength: resultLimits['comment'],
                  enabled: canEnter,
                ),
                if (_error != null) ...[
                  const SizedBox(height: T.s300),
                  StatusBanner(kind: BannerKind.error, title: _error!),
                ],
                const SizedBox(height: T.s300),
                Text(
                    context.t(
                        'المسودة مرئية لمعملك فقط. أرسلها للمراجعة بعد ذلك؛ ولا يراها المريض إلا بعد أن يصدرها مراجع.',
                        'A draft is visible to your lab only. Submit it for review next; the patient sees it only after a reviewer releases it.'),
                    style: AppText.helper(ar)),
                const SizedBox(height: T.s600),
              ]),
            ),
          ]);
        },
      ),
    );
  }
}
