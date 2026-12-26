import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/state/load_cubit.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/util/fmt.dart';
import '../../../../core/widgets/app_text_field.dart';
import '../../../../core/widgets/kit.dart';
import '../../../../core/widgets/status_banner.dart';
import '../../data/lab_models.dart';
import '../../data/lab_repository.dart';
import '../widgets/lab_kit.dart';
import '../widgets/result_editor.dart';

/// L-07 · one result: its lifecycle, its values and the actions this user may
/// take on it. Reviewing records the review; releasing is a second, explicit
/// step, and neither can be done by the person who entered the result.
class LabReportScreen extends StatefulWidget {
  const LabReportScreen({super.key, required this.reportId, this.savedDraft = false});
  final String reportId;
  final bool savedDraft;
  @override
  State<LabReportScreen> createState() => _LabReportScreenState();
}

class _LabReportScreenState extends State<LabReportScreen> {
  final _comment = TextEditingController();
  final List<ResultRowFields> _rows = [];
  List<RowError> _errors = const [];
  String? _notice;
  bool _noticeOk = true;
  bool _seeded = false;

  @override
  void dispose() {
    _comment.dispose();
    for (final r in _rows) {
      r.dispose();
    }
    super.dispose();
  }

  void _seed(LabResult r) {
    if (_seeded) return;
    _seeded = true;
    _comment.text = r.comment;
    final rows = r.rows.isEmpty ? [ResultRowFields()] : r.rows.map(ResultRowFields.from).toList();
    _rows.addAll(rows);
  }

  void _say(String message, bool ok) => setState(() {
        _notice = message;
        _noticeOk = ok;
      });

  void _reload() => context.read<LoadCubit<LabSnapshot>>().load(silent: true);

  Future<void> _saveDraft(LabResult r) async {
    final ar = context.isAr;
    final rows = _rows.map((x) => x.toRow()).toList();
    final errors = LabRepository.validate(rows);
    if (errors.isNotEmpty) {
      setState(() => _errors = errors);
      return;
    }
    final res = await context
        .read<LabRepository>()
        .updateDraft(r.id, rows: rows, comment: _comment.text);
    if (!mounted) return;
    if (!res.ok) {
      setState(() {
        _errors = res.errors;
        _notice = labErrorText(res.error, ar);
        _noticeOk = false;
      });
      return;
    }
    _say(context.t('تم حفظ المسودة.', 'Draft saved.'), true);
    _reload();
  }

  Future<void> _submit(LabResult r) async {
    final ar = context.isAr;
    final ok = await confirmDialog(
      context,
      title: context.t('إرسال للمراجعة؟', 'Submit for review?'),
      body: context.t(
          'تُقفل القيم أثناء مراجعتها من مراجع تشخيصي. يجب أن يراجع هذه النتيجة ويصدرها مراجع آخر.',
          'The values are locked while a diagnostic reviewer checks them. A different reviewer must review and release this result.'),
      confirm: context.t('إرسال للمراجعة', 'Submit for review'),
      cancel: context.t('إلغاء', 'Cancel'),
      destructive: false,
    );
    if (!ok || !mounted) return;
    final res = await context.read<LabRepository>().submit(r.id);
    if (!mounted) return;
    if (!res.ok) {
      _say(labErrorText(res.error, ar), false);
      return;
    }
    _say(context.t('تم الإرسال للمراجعة.', 'Submitted for review.'), true);
    _reload();
  }

  Future<void> _approve(LabResult r) async {
    final ar = context.isAr;
    final ok = await confirmDialog(
      context,
      title: context.t('اعتماد هذه المراجعة؟', 'Approve this review?'),
      body: context.t(
          'الاعتماد يسجل مراجعتك فقط ولا يصدر النتيجة: لن يراها المريض حتى تُصدر.',
          'Approving records your review. It does not release the result: the patient still cannot see it until it is released.'),
      confirm: context.t('اعتماد المراجعة', 'Approve review'),
      cancel: context.t('إلغاء', 'Cancel'),
      destructive: false,
    );
    if (!ok || !mounted) return;
    final res = await context.read<LabRepository>().approve(r.id);
    if (!mounted) return;
    if (!res.ok) {
      _say(labErrorText(res.error, ar), false);
      return;
    }
    _say(context.t('تمت المراجعة. لم تصدر بعد.', 'Reviewed. Not released yet.'), true);
    _reload();
  }

  Future<void> _reject(LabResult r) async {
    final ar = context.isAr;
    final reason = await _askReason();
    if (reason == null || !mounted) return;
    final res = await context.read<LabRepository>().reject(r.id, reason: reason);
    if (!mounted) return;
    if (!res.ok) {
      _say(labErrorText(res.error, ar), false);
      return;
    }
    _say(context.t('أعيدت إلى المعمل للتصحيح.', 'Returned to the lab for correction.'), true);
    _reload();
  }

  Future<void> _release(LabResult r) async {
    final ar = context.isAr;
    final ok = await confirmDialog(
      context,
      title: context.t('إصدار النتيجة للمريض؟', 'Release to the patient?'),
      body: context.t(
          'سيرى ${r.patientName} هذه النتيجة في سجلاته. تُعرض القيم والوحدات والمديات والرموز كما أُدخلت تمامًا.',
          '${r.patientName} will see this result in their records. Values, units, ranges and flags are shown exactly as entered.'),
      confirm: context.t('إصدار للمريض', 'Release to patient'),
      cancel: context.t('إلغاء', 'Cancel'),
      destructive: false,
    );
    if (!ok || !mounted) return;
    final res = await context.read<LabRepository>().release(r.id);
    if (!mounted) return;
    if (!res.ok) {
      _say(labErrorText(res.error, ar), false);
      return;
    }
    _say(context.t('صدرت للمريض.', 'Released to the patient.'), true);
    _reload();
  }

  Future<String?> _askReason() {
    final controller = TextEditingController();
    String? error;
    return showDialog<String>(
      context: context,
      builder: (c) => StatefulBuilder(
        builder: (c, setInner) {
          final ar = c.isAr;
          return Dialog(
            backgroundColor: T.surface,
            shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(T.rXl)),
            insetPadding: const EdgeInsets.all(T.s500),
            child: SingleChildScrollView(
              padding: const EdgeInsets.all(T.s500),
              child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                Text(c.t('إعادة للتصحيح', 'Return for correction'),
                    style: AppText.titleSection(ar)),
                const SizedBox(height: T.s400),
                AppTextField(
                  controller: controller,
                  label: c.t('السبب', 'Reason'),
                  helper: c.t('يظهر لفريق المعمل مع النتيجة.', 'Shown to the lab with the result.'),
                  maxLength: resultLimits['comment'],
                  errorText: error,
                ),
                const SizedBox(height: T.s400),
                TextButton(
                  onPressed: () {
                    final why = controller.text.trim();
                    if (why.length < rejectReasonMin) {
                      setInner(() => error = c.t('اكتب سببًا من $rejectReasonMin أحرف على الأقل.',
                          'Write a reason of at least $rejectReasonMin characters.'));
                      return;
                    }
                    Navigator.pop(c, why);
                  },
                  child: Text(c.t('إعادة للتصحيح', 'Return for correction')),
                ),
                TextButton(
                  onPressed: () => Navigator.pop(c),
                  child: Text(c.t('إلغاء', 'Cancel')),
                ),
              ]),
            ),
          );
        },
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return PageFrame(
      child: BlocBuilder<LoadCubit<LabSnapshot>, Load<LabSnapshot>>(
        builder: (context, load) {
          final s = load.data;
          final r = s?.result(widget.reportId);
          if (s == null || r == null) {
            return Column(children: [
              AppTopBar(title: context.t('التقرير', 'Report')),
              Expanded(
                child: EmptyState(
                  icon: Icons.error_outline,
                  title: context.t('التقرير غير متاح', 'Report not available'),
                  body: context.t('هذا التقرير لا يخص معملك، أو الرابط غير صحيح.',
                      'This report does not belong to your laboratory, or the link is wrong.'),
                ),
              ),
            ]);
          }
          _seed(r);
          final acts = s.actionsFor(r);
          final canEdit = acts.contains('edit');
          final own = s.isOwnWork(r);

          return Column(children: [
            AppTopBar(
              title: context.t('النتيجة: ${r.testName}', 'Result: ${r.testName}'),
              subtitle: '${r.patientName} · ${Fmt.dayMonth(r.date, ar)}',
            ),
            Expanded(
              child: ListView(padding: screenPad, children: [
                if (widget.savedDraft && _notice == null)
                  StatusBanner(
                    kind: BannerKind.success,
                    title: context.t('تم حفظ المسودة. راجع القيم ثم أرسلها للمراجعة.',
                        'Draft saved. Check the values, then submit it for review.'),
                  ),
                if (_notice != null) ...[
                  StatusBanner(
                      kind: _noticeOk ? BannerKind.success : BannerKind.error,
                      title: _notice!),
                  const SizedBox(height: T.s200),
                ],
                Row(children: [
                  reportPill(context, r.status),
                  const Spacer(),
                  Text(r.id, style: AppText.value()),
                ]),
                const SizedBox(height: T.s300),
                ReportStepper(status: r.status),
                const SizedBox(height: T.s400),
                AppCard(
                  child: Column(children: [
                    KvBlock(context.t('المريض', 'Patient'), '${r.patientName} · ${r.patientId}'),
                    KvBlock(context.t('التحليل', 'Test'), r.testName),
                    KvBlock(context.t('الحجز · الزيارة', 'Booking · encounter'),
                        '${r.bookingId} · ${r.encounter}', mono: true),
                    KvBlock(context.t('العينة', 'Specimen'), r.specimenBarcode, mono: true),
                    KvBlock(context.t('أدخلها', 'Entered by'), r.authorName ?? '—'),
                    if (r.reviewedByName != null)
                      KvBlock(context.t('راجعها', 'Reviewed by'), r.reviewedByName!),
                    if (r.releasedByName != null)
                      KvBlock(context.t('أصدرها', 'Released by'), r.releasedByName!),
                  ]),
                ),
                const SizedBox(height: T.s300),
                if (r.returnedReason != null && r.returnedReason!.isNotEmpty && canEdit)
                  StatusBanner(
                    kind: BannerKind.warning,
                    title: context.t('أعيدت للتصحيح', 'Returned for correction'),
                    body: '${r.returnedReason} — ${r.returnedBy ?? ''}',
                  ),
                if (r.status == LabReportStatus.underReview && own)
                  StatusBanner(
                    kind: BannerKind.warning,
                    title: labErrorText('self-review-not-allowed', ar),
                  )
                else if (r.status == LabReportStatus.underReview && !s.isReviewer)
                  StatusBanner(
                    kind: BannerKind.info,
                    title: context.t('بانتظار مراجع تشخيصي. لا يستطيع المريض رؤية هذه النتيجة.',
                        'Waiting for a diagnostic reviewer. The patient cannot see this result.'),
                  ),
                if (r.status == LabReportStatus.reviewed)
                  StatusBanner(
                    kind: BannerKind.warning,
                    title: context.t('تمت المراجعة — لم تصدر', 'Reviewed — not released'),
                    body: context.t('لا يستطيع المريض رؤية هذه النتيجة حتى يصدرها مراجع.',
                        'The patient cannot see this result until a reviewer releases it.'),
                  ),
                if (r.status == LabReportStatus.released)
                  StatusBanner(
                    kind: BannerKind.success,
                    title: context.t('صادرة: مرئية في تقارير المريض وملفه الطبي.',
                        'Released: visible in the patient’s reports and medical record.'),
                    body: context.t('الإشعارات غير مفعّلة في هذا العرض.',
                        'Notifications are not simulated in this build.'),
                  ),
                const SizedBox(height: T.s300),
                if (canEdit)
                  ResultEditor(
                    rows: _rows,
                    errors: _errors,
                    enabled: true,
                    onAdd: () {
                      if (_rows.length >= resultLimits['rows']!) return;
                      setState(() => _rows.add(ResultRowFields()));
                    },
                    onRemove: (i) => setState(() {
                      if (_rows.length > 1) {
                        _rows.removeAt(i).dispose();
                      }
                      _errors = const [];
                    }),
                    onChanged: () {
                      if (_errors.isNotEmpty) setState(() => _errors = const []);
                    },
                  )
                else
                  ResultValues(rows: r.rows),
                if (r.comment.isNotEmpty) ...[
                  const SizedBox(height: T.s300),
                  Text('${context.t('ملاحظة المعمل', 'Lab comment')}: ${r.comment}',
                      style: AppText.bodyS(ar)),
                ],
                if (canEdit) ...[
                  const SizedBox(height: T.s400),
                  AppTextField(
                    controller: _comment,
                    label: context.t('ملاحظة للمراجع (اختياري)', 'Comment for the reviewer (optional)'),
                    maxLength: resultLimits['comment'],
                  ),
                ],
                const SizedBox(height: T.s400),
                Wrap(spacing: T.s200, runSpacing: T.s200, children: [
                  if (canEdit)
                    MiniButton(context.t('حفظ المسودة', 'Save draft'), onTap: () => _saveDraft(r)),
                  if (acts.contains('submit'))
                    MiniButton(context.t('إرسال للمراجعة', 'Submit for review'),
                        kind: MiniButtonKind.primary, onTap: () => _submit(r)),
                  if (acts.contains('approve'))
                    MiniButton(context.t('اعتماد المراجعة', 'Approve review'),
                        kind: MiniButtonKind.primary, onTap: () => _approve(r)),
                  if (acts.contains('reject'))
                    MiniButton(context.t('إعادة للتصحيح…', 'Return for correction…'),
                        kind: MiniButtonKind.destructive, onTap: () => _reject(r)),
                  if (acts.contains('release'))
                    MiniButton(context.t('إصدار للمريض…', 'Release to patient…'),
                        kind: MiniButtonKind.primary, onTap: () => _release(r)),
                ]),
                if (r.status == LabReportStatus.underReview && own)
                  Padding(
                    padding: const EdgeInsets.only(top: T.s300),
                    child: Text(
                        context.t(
                            'هذه النتيجة أدخلتها أنت، لذلك لا تظهر لك أزرار المراجعة أو الإصدار.',
                            'You entered this result, so the review and release buttons are not shown for it.'),
                        style: AppText.helper(ar)),
                  ),
                const SizedBox(height: T.s500),
                Text(context.t('السجل', 'History'), style: AppText.labelM(ar)),
                const SizedBox(height: T.s200),
                if (r.history.isEmpty)
                  Text(context.t('لا توجد تغييرات مسجلة.', 'No recorded changes.'),
                      style: AppText.helper(ar))
                else
                  for (final h in r.history)
                    Padding(
                      padding: const EdgeInsets.only(bottom: 6),
                      child: Text(
                        '${labReportStatusLabel(h.status, ar)} · ${Fmt.dayMonth(h.at, ar)} ${_hm(h.at)} · ${h.by}'
                        '${h.note == null ? '' : ' — ${h.note}'}',
                        style: AppText.helper(ar),
                      ),
                    ),
                const SizedBox(height: T.s600),
              ]),
            ),
          ]);
        },
      ),
    );
  }

  static String _hm(DateTime d) =>
      '${d.hour.toString().padLeft(2, '0')}:${d.minute.toString().padLeft(2, '0')}';
}
