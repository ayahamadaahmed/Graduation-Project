import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/network/api_exception.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/widgets/app_button.dart';
import '../../../../core/widgets/kit.dart';
import '../../../../core/widgets/status_banner.dart';
import '../../data/ai_report_models.dart';
import '../../data/ai_report_repository.dart';

/// One draft: read the AI text, fix the SOAP sections, then approve or reject.
/// Approving is the only way this text reaches the patient's record.
class AiReportDetailScreen extends StatefulWidget {
  const AiReportDetailScreen({super.key, required this.id, this.seed});

  final String id;
  final AiReport? seed;

  @override
  State<AiReportDetailScreen> createState() => _State();
}

class _State extends State<AiReportDetailScreen> {
  final _subjective = TextEditingController();
  final _objective = TextEditingController();
  final _assessment = TextEditingController();
  final _plan = TextEditingController();

  AiReport? _report;
  Soap _saved = const Soap();
  bool _loading = true;
  bool _saving = false;
  ApiException? _error;

  @override
  void initState() {
    super.initState();
    _apply(widget.seed);
    _load();
  }

  void _apply(AiReport? r) {
    if (r == null) return;
    _report = r;
    _saved = r.soap;
    _subjective.text = r.soap.subjective;
    _objective.text = r.soap.objective;
    _assessment.text = r.soap.assessment;
    _plan.text = r.soap.plan;
  }

  Future<void> _load() async {
    try {
      final r = await context.read<AiReportRepository>().get(widget.id);
      if (!mounted) return;
      setState(() {
        _apply(r);
        _loading = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _error = ApiException.from(e);
        _loading = false;
      });
    }
  }

  Soap get _draft => Soap(
        subjective: _subjective.text.trim(),
        objective: _objective.text.trim(),
        assessment: _assessment.text.trim(),
        plan: _plan.text.trim(),
      );

  bool get _dirty =>
      _draft.subjective != _saved.subjective ||
      _draft.objective != _saved.objective ||
      _draft.assessment != _saved.assessment ||
      _draft.plan != _saved.plan;

  Future<void> _save() async {
    final report = _report;
    if (report == null) return;
    setState(() => _saving = true);
    try {
      final updated = await context
          .read<AiReportRepository>()
          .saveSoap(report.id, _draft, report.version);
      if (!mounted) return;
      setState(() {
        _apply(updated);
        _saving = false;
      });
      toast(context, context.t('تم حفظ المسودة', 'Draft saved'));
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _saving = false;
        _error = ApiException.from(e);
      });
    }
  }

  Future<void> _approve() async {
    final report = _report;
    if (report == null) return;
    final result = await showAppSheet<Map<String, dynamic>>(
      context,
      title: context.t('اعتماد النوتة', 'Approve the note'),
      builder: (c) => _ApproveSheet(ar: c.isAr),
    );
    if (result == null || !mounted) return;
    final checklist = <String, bool>{
      'subjective': true,
      'objective': true,
      'assessment': true,
      'plan': true,
      'attested': true,
    };
    try {
      await context
          .read<AiReportRepository>()
          .approve(report.id, checklist, result['note']?.toString());
      if (!mounted) return;
      setState(() {
        _report = report.copyWith(status: AiReportStatus.approved, signedAt: DateTime.now());
        _saved = _draft;
      });
      toast(context, context.t('تم اعتماد النوتة وإضافتها للسجل', 'The note is approved and added to the record'));
    } catch (e) {
      if (!mounted) return;
      setState(() => _error = ApiException.from(e));
    }
  }

  Future<void> _reject() async {
    final report = _report;
    if (report == null) return;
    final reason = await showDialog<String>(
      context: context,
      builder: (c) => const _RejectDialog(),
    );
    if (reason == null || !mounted) return;
    try {
      await context.read<AiReportRepository>().reject(report.id, reason);
      if (!mounted) return;
      setState(() {
        _report = report.copyWith(status: AiReportStatus.rejected, rejectionReason: reason);
      });
      toast(context, context.t('تم رفض المسودة', 'The draft is rejected'));
    } catch (e) {
      if (!mounted) return;
      setState(() => _error = ApiException.from(e));
    }
  }

  @override
  void dispose() {
    _subjective.dispose();
    _objective.dispose();
    _assessment.dispose();
    _plan.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final report = _report;
    final readOnly = report == null || !report.isDraft;
    return PageFrame(
      bottom: readOnly
          ? null
          : Row(children: [
              Expanded(
                child: AppButton(
                  kind: AppButtonKind.secondary,
                  label: context.t('إلغاء التعديل', 'Cancel edits'),
                  onPressed: _dirty && !_saving
                      ? () => setState(() {
                            _subjective.text = _saved.subjective;
                            _objective.text = _saved.objective;
                            _assessment.text = _saved.assessment;
                            _plan.text = _saved.plan;
                          })
                      : null,
                ),
              ),
              const SizedBox(width: T.s300),
              Expanded(
                child: AppButton(
                  label: context.t('حفظ المسودة', 'Save draft'),
                  loading: _saving,
                  onPressed: _dirty ? _save : null,
                ),
              ),
            ]),
      child: Column(children: [
        AppTopBar(
          title: report?.patientName ?? context.t('مراجعة النوتة', 'Note review'),
          subtitle: report == null
              ? null
              : '${report.encounterId} · ${report.modelVersion ?? ''}',
        ),
        Expanded(
          child: _loading && report == null
              ? Padding(padding: screenPad, child: const SkeletonList(count: 4))
              : ListView(padding: screenPad, children: [
                  if (_error != null) ...[
                    StatusBanner(
                      kind: BannerKind.error,
                      title: context.t('تعذّر إكمال العملية', "That didn't go through"),
                      body: _error!.message,
                    ),
                    const SizedBox(height: T.s300),
                  ],
                  StatusBanner(
                    kind: BannerKind.warning,
                    title: context.t('مسودة ذكاء اصطناعي — ليست جزءًا من سجل المريض',
                        'AI draft — not part of the patient record'),
                    body: context.t(
                      'لا شيء هنا يُحفظ في ملف المريض قبل اعتمادك.',
                      'Nothing here reaches the patient file before you approve it.',
                    ),
                  ),
                  const SizedBox(height: T.s300),
                  if (report != null && report.warnings.isNotEmpty) ...[
                    AppCard(
                      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        Text(context.t('ملاحظات المساعد', "The assistant's flags"), style: AppText.heading(ar)),
                        const SizedBox(height: T.s200),
                        for (final w in report.warnings)
                          Padding(
                            padding: const EdgeInsets.only(bottom: 6),
                            child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                              const Icon(Icons.info_outline, size: 16, color: T.info),
                              const SizedBox(width: T.s200),
                              Expanded(child: Text(w, style: AppText.bodyS(ar))),
                            ]),
                          ),
                        if (report.confidence != null) ...[
                          const SizedBox(height: T.s200),
                          Text(
                            context.t(
                              'ثقة النموذج ${(report.confidence! * 100).round()}% — رقم للاسترشاد فقط، مش تقييم سريري.',
                              'Model confidence ${(report.confidence! * 100).round()}% — informational only, not a clinical judgement.',
                            ),
                            style: AppText.helper(ar),
                          ),
                        ],
                      ]),
                    ),
                    const SizedBox(height: T.s300),
                  ],
                  _field(context, 'S', context.t('الشكوى والملاحظات الذاتية', 'Subjective'), _subjective, readOnly),
                  _field(context, 'O', context.t('الفحص والملاحظات الموضوعية', 'Objective'), _objective, readOnly),
                  _field(context, 'A', context.t('التقييم', 'Assessment'), _assessment, readOnly),
                  _field(context, 'P', context.t('الخطة', 'Plan'), _plan, readOnly),
                  if (!readOnly) ...[
                    const SizedBox(height: T.s200),
                    AppButton(
                      icon: Icons.check_circle_outline,
                      label: context.t('اعتماد النوتة', 'Approve the note'),
                      onPressed: _dirty ? null : _approve,
                    ),
                    const SizedBox(height: T.s200),
                    if (_dirty)
                      Text(
                        context.t('احفظ تعديلاتك قبل الاعتماد.', 'Save your edits before approving.'),
                        style: AppText.helper(ar),
                      ),
                    AppButton(
                      kind: AppButtonKind.destructive,
                      label: context.t('رفض المسودة', 'Reject the draft'),
                      onPressed: _reject,
                    ),
                  ] else if (report != null) ...[
                    const SizedBox(height: T.s200),
                    StatusBanner(
                      kind: report.status == AiReportStatus.approved ? BannerKind.success : BannerKind.error,
                      title: report.status == AiReportStatus.approved
                          ? context.t('معتمدة — أُضيفت لسجل المريض', 'Approved — added to the patient record')
                          : context.t('مرفوضة — لن تُضاف للسجل', 'Rejected — not added to the record'),
                      body: report.rejectionReason,
                    ),
                  ],
                  const SizedBox(height: T.s800),
                ]),
        ),
      ]),
    );
  }

  Widget _field(BuildContext context, String letter, String label, TextEditingController c, bool readOnly) {
    final ar = context.isAr;
    return Padding(
      padding: const EdgeInsets.only(bottom: T.s300),
      child: AppCard(
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            Container(
              width: 24,
              height: 24,
              alignment: Alignment.center,
              decoration: BoxDecoration(color: T.forest50, borderRadius: BorderRadius.circular(T.rS)),
              child: Text(letter, style: AppText.labelS(ar, T.forest700)),
            ),
            const SizedBox(width: T.s200),
            Text(label, style: AppText.labelM(ar)),
          ]),
          const SizedBox(height: T.s200),
          TextField(
            controller: c,
            readOnly: readOnly,
            minLines: 3,
            maxLines: 8,
            style: AppText.bodyM(ar),
            decoration: InputDecoration(
              filled: true,
              fillColor: readOnly ? T.sunken : T.surface,
              contentPadding: const EdgeInsets.all(T.s300),
              border: OutlineInputBorder(
                borderRadius: BorderRadius.circular(T.rM),
                borderSide: const BorderSide(color: T.borderSubtle),
              ),
            ),
            onChanged: (_) => setState(() {}),
          ),
        ]),
      ),
    );
  }
}

/// Five ticks, none pre-ticked: the confirm button stays disabled until all
/// five are on.
class _ApproveSheet extends StatefulWidget {
  const _ApproveSheet({required this.ar});
  final bool ar;

  @override
  State<_ApproveSheet> createState() => _ApproveSheetState();
}

class _ApproveSheetState extends State<_ApproveSheet> {
  final Map<String, bool> _ticks = {
    'S': false,
    'O': false,
    'A': false,
    'P': false,
    'attested': false,
  };
  final _note = TextEditingController();

  @override
  void dispose() {
    _note.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final ar = widget.ar;
    final all = _ticks.values.every((v) => v);
    final rows = <(String, String, String)>[
      ('S', context.t('راجعت الشكوى والملاحظات الذاتية', 'I reviewed Subjective'), context.t('الشكوى', 'Subjective')),
      ('O', context.t('راجعت الفحص والملاحظات الموضوعية', 'I reviewed Objective'), context.t('الفحص', 'Objective')),
      ('A', context.t('راجعت التقييم', 'I reviewed Assessment'), context.t('التقييم', 'Assessment')),
      ('P', context.t('راجعت الخطة', 'I reviewed Plan'), context.t('الخطة', 'Plan')),
      ('attested', context.t('أشهد أنني راجعت النص وأتحمل مسؤوليته الطبية', 'I attest that I reviewed this text and take clinical responsibility for it'), ''),
    ];
    return Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      for (final r in rows)
        CheckboxListTile(
          value: _ticks[r.$1],
          onChanged: (v) => setState(() => _ticks[r.$1] = v ?? false),
          controlAffinity: ListTileControlAffinity.leading,
          contentPadding: EdgeInsets.zero,
          title: Text(r.$2, style: AppText.bodyM(ar)),
        ),
      const SizedBox(height: T.s200),
      Text(context.t('ملاحظة اختيارية', 'Optional note'), style: AppText.labelM(ar)),
      const SizedBox(height: T.s100),
      TextField(controller: _note, maxLines: 2, style: AppText.input(ar)),
      const SizedBox(height: T.s400),
      AppButton(
        label: context.t('اعتماد نهائي', 'Approve'),
        onPressed: all ? () => Navigator.pop(context, {'note': _note.text.trim()}) : null,
      ),
      const SizedBox(height: T.s200),
      Text(
        context.t('الاعتماد يضيف النص لسجل المريض باسمك.', 'Approving adds this text to the patient record under your name.'),
        style: AppText.helper(ar),
      ),
    ]);
  }
}

class _RejectDialog extends StatefulWidget {
  const _RejectDialog();
  @override
  State<_RejectDialog> createState() => _RejectDialogState();
}

class _RejectDialogState extends State<_RejectDialog> {
  final _reason = TextEditingController();
  @override
  void dispose() {
    _reason.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final ok = _reason.text.trim().length >= 10;
    return AlertDialog(
      title: Text(context.t('رفض المسودة', 'Reject the draft'), style: AppText.heading(ar)),
      content: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text(
          context.t('اكتب سبب الرفض (10 أحرف على الأقل) — يوصل لفريق الذكاء الاصطناعي.',
              'Give a reason (at least 10 characters). It goes back to the AI team.'),
          style: AppText.bodyS(ar),
        ),
        const SizedBox(height: T.s300),
        TextField(
          controller: _reason,
          maxLines: 3,
          style: AppText.input(ar),
          onChanged: (_) => setState(() {}),
        ),
      ]),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: Text(context.t('إلغاء', 'Cancel'))),
        TextButton(
          onPressed: ok ? () => Navigator.pop(context, _reason.text.trim()) : null,
          child: Text(context.t('رفض', 'Reject')),
        ),
      ],
    );
  }
}
