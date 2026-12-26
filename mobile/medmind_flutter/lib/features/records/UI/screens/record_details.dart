import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'package:url_launcher/url_launcher.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/network/api_exception.dart';
import '../../../../core/state/load_cubit.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/util/fmt.dart';
import '../../../../core/widgets/app_button.dart';
import '../../../../core/widgets/kit.dart';
import '../../../../core/widgets/status_banner.dart';
import '../../data/records_models.dart';
import '../../data/records_repository.dart';
import 'records_screen.dart';

/// P-31 Report detail (+ amended). Analyte rows: value, unit, printed range
/// bar and the lab flag exactly as issued. Flags are ink-outlined, never
/// red, never interpreted.
class ReportDetailScreen extends StatelessWidget {
  const ReportDetailScreen({super.key, required this.id});
  final String id;
  @override
  Widget build(BuildContext context) => BlocProvider(
        create: (c) => LoadCubit<ReportDetail>(() => c.read<RecordsRepository>().report(id)),
        child: Builder(builder: (context) {
          final ar = context.isAr;
          final load = context.watch<LoadCubit<ReportDetail>>().state;
          final r = load.data;
          return PageFrame(
            fullBleedTop: true,
            child: ListView(padding: EdgeInsets.zero, children: [
              ForestHeader(child: Column(children: [
                AppTopBar(onDark: true, actions: [RoundIconButton(Icons.ios_share, onDark: true, label: context.t('مشاركة', 'Share'), onTap: () => toast(context, context.t('شارك الملف من شاشة المستند.', 'Share the file from the document screen.')))]),
                Padding(padding: const EdgeInsets.fromLTRB(T.s500, T.s100, T.s500, T.s800 + T.s200), child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(r?.title ?? '', style: AppText.displayM(ar, T.textOnFocusPrimary)),
                  const SizedBox(height: T.s200),
                  if (r != null) Text([r.provider, if (r.branch.isNotEmpty) r.branch, if (r.released != null) '${context.t('صدرت', 'released')} ${Fmt.dayMonth(r.released!, ar)}', '${context.t('مراجعة', 'revision')} ${r.revision}'].where((e) => e.isNotEmpty).join(' · '), style: AppText.bodyS(ar, T.textOnFocusSecondary)),
                  if (load.demo) const Padding(padding: EdgeInsets.only(top: T.s200), child: DemoBadge()),
                ])),
              ])),
              Transform.translate(
                offset: const Offset(0, -T.s800),
                child: Padding(padding: const EdgeInsets.symmetric(horizontal: T.s500), child: load.isLoading ? const SkeletonList(count: 2) : load.isError ? ErrorView(error: load.error, onRetry: () => context.read<LoadCubit<ReportDetail>>().load()) : _Body(r: r!)),
              ),
            ]),
          );
        }),
      );
}

class _Body extends StatelessWidget {
  const _Body({required this.r});
  final ReportDetail r;
  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      if (r.amended) Padding(padding: const EdgeInsets.only(bottom: T.s300), child: StatusBanner(kind: BannerKind.warning, title: context.t('تم تعديل هذا التقرير', 'This report was amended'), body: [if (r.amendReason != null) '${context.t('سبب التعديل', 'Reason')}: ${r.amendReason}', if (r.amendedAt != null) '${context.t('تاريخ التعديل', 'Amended on')} ${Fmt.dayMonth(r.amendedAt!, ar)}'].join('. '))),
      if (r.analytes.isNotEmpty)
        AppCard(child: Column(children: [for (var i = 0; i < r.analytes.length; i++) ...[if (i > 0) const Divider(height: T.s600, color: T.borderSubtle), AnalyteRow(a: r.analytes[i])]])),
      if (r.analytes.isEmpty && r.text != null) AppCard(child: Text(r.text!, style: AppText.bodyM(ar))),
      if (r.analytes.isEmpty && r.text == null) AppCard(child: Text(context.t('لا توجد نتائج مفصلة لعرضها هنا. افتح المستند المرفق.', 'No itemised results to show here. Open the attached document.'), style: AppText.bodyS(ar))),
      const SizedBox(height: T.s300),
      StatusBanner(kind: BannerKind.info, title: context.t('ناقش هذه النتائج مع طبيبك', 'Talk to your doctor about these results'), body: context.t('لا يقدم MedMind تفسيرًا طبيًا. العلامات تظهر كما أصدرها المعمل.', 'MedMind does not interpret results. Flags appear exactly as the lab issued them.')),
      if (r.documents.isNotEmpty) ...[
        SectionTitle(context.t('المستندات', 'Documents')),
        ListGroup(children: [for (final d in r.documents) NavRow(title: d.name, subtitle: '${d.mime.contains('pdf') ? 'PDF' : d.mime}${d.size == null ? '' : ' · ${(d.size! / 1024).round()} KB'}', icon: Icons.insert_drive_file_outlined, onTap: () => pushIn(context, DocumentViewerScreen(reportId: r.id, doc: d)))]),
      ],
      const SizedBox(height: T.s800),
    ]);
  }
}

class AnalyteRow extends StatelessWidget {
  const AnalyteRow({super.key, required this.a});
  final Analyte a;
  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final n = a.number;
    double? pos;
    if (n != null && a.low != null && a.high != null && a.high! > a.low!) {
      final span = a.high! - a.low!;
      pos = ((n - (a.low! - span * .4)) / (span * 1.8)).clamp(0.0, 1.0);
    }
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Row(children: [
        Expanded(child: Text(a.name, style: AppText.heading(ar))),
        Directionality(textDirection: TextDirection.ltr, child: Row(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.baseline, textBaseline: TextBaseline.alphabetic, children: [Text(a.value, style: AppText.value().copyWith(fontSize: 22)), const SizedBox(width: 4), Text(a.unit, style: AppText.unit())])),
      ]),
      if (pos != null) ...[
        const SizedBox(height: T.s200),
        Directionality(textDirection: TextDirection.ltr, child: SizedBox(height: 22, child: LayoutBuilder(builder: (c, box) {
          final w = box.maxWidth;
          final lo = w * (.4 / 1.8);
          final hi = w * (1.4 / 1.8);
          return Stack(clipBehavior: Clip.none, children: [
            Positioned(left: 0, right: 0, top: 9, child: Container(height: 4, decoration: BoxDecoration(color: T.lime200, borderRadius: BorderRadius.circular(2)))),
            Positioned(left: lo, width: hi - lo, top: 7, child: Container(height: 8, decoration: BoxDecoration(color: T.forest100, border: Border.all(color: T.forest300), borderRadius: BorderRadius.circular(4)))),
            Positioned(left: (w * pos! - 1.5).clamp(0, w - 3), top: 1, child: Container(width: 3, height: 20, color: T.textPrimary)),
          ]);
        }))),
      ],
      const SizedBox(height: T.s200),
      Row(children: [
        if (a.flag != null)
          Container(padding: const EdgeInsets.symmetric(horizontal: T.s200, vertical: 3), decoration: BoxDecoration(borderRadius: BorderRadius.circular(999), border: Border.all(color: T.textPrimary, width: 1.2)), child: Row(mainAxisSize: MainAxisSize.min, children: [const Icon(Icons.flag_outlined, size: 13), const SizedBox(width: 4), Text('${context.t('علامة المعمل', 'Lab flag')}: ${a.flag}', style: AppText.labelS(ar, T.textPrimary).copyWith(fontWeight: FontWeight.w600))]))
        else if (a.low != null && a.high != null)
          StatusPill(context.t('ضمن النطاق المطبوع', 'Within printed range'), icon: Icons.info_outline),
        const Spacer(),
        if (a.low != null && a.high != null) Directionality(textDirection: TextDirection.ltr, child: Text('ref ${a.low}–${a.high}', style: AppText.unit())),
      ]),
    ]);
  }
}

/// P-32 Document viewer. Files open in the phone's viewer through a
/// short-lived signed link from the API; the link is never stored.
class DocumentViewerScreen extends StatefulWidget {
  const DocumentViewerScreen({super.key, required this.reportId, required this.doc});
  final String reportId;
  final ReportDoc doc;
  @override
  State<DocumentViewerScreen> createState() => _DocState();
}

class _DocState extends State<DocumentViewerScreen> {
  bool _busy = false;
  String? _err;

  Future<void> _open() async {
    setState(() { _busy = true; _err = null; });
    try {
      final url = await context.read<RecordsRepository>().documentUrl(widget.reportId, widget.doc.id);
      await launchUrl(Uri.parse(url), mode: LaunchMode.externalApplication);
    } catch (e) {
      _err = ApiException.from(e).isNetwork ? context.t('تعذّر الاتصال', "Can't connect") : context.t('تعذّر فتح الملف', "Couldn't open the file");
    }
    if (mounted) setState(() => _busy = false);
  }

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return PageFrame(
      child: Column(children: [
        AppTopBar(title: widget.doc.name, subtitle: context.t('ينتهي الرابط خلال 10 دقائق', 'The link expires in 10 minutes')),
        Expanded(child: ListView(padding: screenPad, children: [
          AppCard(child: Column(children: [const SizedBox(height: T.s400), const Icon(Icons.picture_as_pdf_outlined, size: 56, color: T.forest700), const SizedBox(height: T.s300), Text(widget.doc.name, style: AppText.heading(ar)), const SizedBox(height: T.s400),
            if (_err != null) Padding(padding: const EdgeInsets.only(bottom: T.s300), child: StatusBanner(kind: BannerKind.error, title: _err!)),
            AppButton(label: context.t('فتح الملف', 'Open file'), icon: Icons.open_in_new, loading: _busy, onPressed: _open),
            const SizedBox(height: T.s200),
            AppButton(kind: AppButtonKind.secondary, icon: Icons.ios_share, label: context.t('مشاركة', 'Share'), onPressed: () async {
              final ok = await confirmDialog(context, destructive: false, title: context.t('مشاركة ملف صحي؟', 'Share a health file?'), body: context.t('هذا الملف يحتوي على بيانات صحية خاصة بك. أي شخص تشاركه معه سيتمكن من قراءته. شارك فقط مع من تثق به.', 'This file contains your private health data. Anyone you share it with can read it. Share only with people you trust.'), confirm: context.t('متابعة المشاركة', 'Continue sharing'), cancel: context.t('إلغاء', 'Cancel'));
              if (ok) await _open();
            }),
            const SizedBox(height: T.s400),
          ])),
        ])),
      ]),
    );
  }
}

/// P-33 Clinical note.
class ClinicalNoteScreen extends StatelessWidget {
  const ClinicalNoteScreen({super.key, required this.id});
  final String id;
  @override
  Widget build(BuildContext context) => BlocProvider(
        create: (c) => LoadCubit<NoteDetail>(() => c.read<RecordsRepository>().note(id)),
        child: Builder(builder: (context) {
          final ar = context.isAr;
          final load = context.watch<LoadCubit<NoteDetail>>().state;
          return PageFrame(child: Column(children: [
            AppTopBar(title: context.t('ملاحظة الطبيب', "Doctor's note")),
            Expanded(child: ListView(padding: screenPad, children: [
              LoadView<NoteDetail>(load: load, onRetry: () => context.read<LoadCubit<NoteDetail>>().load(), builder: (c, n) => Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                Text(n.title, style: AppText.displayM(ar)),
                const SizedBox(height: T.s200),
                Text([n.doctor, n.provider, if (n.signed != null) '${c.t('وُقّعت', 'signed')} ${Fmt.dayMonth(n.signed!, ar)}', if (n.released != null) '${c.t('أتيحت', 'released')} ${Fmt.dayMonth(n.released!, ar)}'].where((e) => e.isNotEmpty).join(' · '), style: AppText.bodyS(ar)),
                const Divider(height: T.s600, color: T.borderSubtle),
                Text(n.body, style: AppText.bodyL(ar).copyWith(height: 1.9)),
              ])),
            ])),
          ]));
        }),
      );
}

/// P-34 Visit / service event.
class VisitEventScreen extends StatelessWidget {
  const VisitEventScreen({super.key, required this.id});
  final String id;
  @override
  Widget build(BuildContext context) => BlocProvider(
        create: (c) => LoadCubit<ServiceEvent>(() => c.read<RecordsRepository>().service(id)),
        child: Builder(builder: (context) {
          final ar = context.isAr;
          final load = context.watch<LoadCubit<ServiceEvent>>().state;
          return PageFrame(child: Column(children: [
            AppTopBar(title: load.data?.title ?? context.t('زيارة', 'Visit'), subtitle: load.data == null ? null : '${load.data!.provider}${load.data!.date == null ? '' : ' · ${Fmt.dayMonth(load.data!.date!, ar)}'}'),
            Expanded(child: ListView(padding: screenPad, children: [
              LoadView<ServiceEvent>(load: load, onRetry: () => context.read<LoadCubit<ServiceEvent>>().load(), builder: (c, e) => Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                ListGroup(children: [
                  if (e.type.isNotEmpty) KvRow(c.t('نوع الزيارة', 'Visit type'), e.type),
                  KvRow(c.t('الحالة', 'Status'), null, widget: StatusPill(e.status == 'completed' ? c.t('مكتملة', 'Completed') : e.status, icon: Icons.check)),
                ]),
                if (e.related.isNotEmpty) ...[SectionTitle(c.t('سجلات هذه الزيارة', 'Records from this visit')), ListGroup(children: [for (final r in e.related) RecordRow(r: r)])],
              ])),
            ])),
          ]));
        }),
      );
}
