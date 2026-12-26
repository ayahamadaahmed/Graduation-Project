import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/state/load_cubit.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/widgets/app_text_field.dart';
import '../../../../core/widgets/kit.dart';
import '../../../../core/widgets/status_banner.dart';
import '../../data/lab_models.dart';
import '../../data/lab_repository.dart';
import '../widgets/lab_kit.dart';
import 'lab_dialogs.dart';
import 'lab_report_screen.dart';
import 'lab_result_entry_screen.dart';

/// L-04 / L-05 · lab bookings and specimen collection. Appointment changes
/// stay with the lab front desk; lab staff collect specimens and enter results.
class LabBookingsScreen extends StatefulWidget {
  const LabBookingsScreen({
    super.key,
    this.initialView = 'today',
    this.asPushed = false,
  });

  final String initialView;
  final bool asPushed;

  @override
  State<LabBookingsScreen> createState() => _LabBookingsScreenState();
}

class _LabBookingsScreenState extends State<LabBookingsScreen> {
  static const _views = ['today', 'arrived', 'collected', 'upcoming', 'pending', 'all'];
  final _search = TextEditingController();
  late String _view = widget.initialView;
  String? _notice;
  bool _noticeOk = true;

  @override
  void dispose() {
    _search.dispose();
    super.dispose();
  }

  void _say(String message, bool ok) => setState(() {
        _notice = message;
        _noticeOk = ok;
      });

  void _reload() => context.read<LoadCubit<LabSnapshot>>().load(silent: true);

  String _label(BuildContext c, String key) {
    switch (key) {
      case 'today':
        return c.t('اليوم', 'Today');
      case 'arrived':
        return c.t('حضروا · سحب العينة', 'Arrived · collect');
      case 'collected':
        return c.t('مسحوبة · قيد التحليل', 'Collected · in progress');
      case 'upcoming':
        return c.t('القادمة', 'Upcoming');
      case 'pending':
        return c.t('الطلبات', 'Requests');
      default:
        return c.t('الكل', 'All');
    }
  }

  Future<void> _startProcessing(LabBooking b) async {
    final ar = context.isAr;
    final r = await context.read<LabRepository>().startProcessing(b.id);
    if (!mounted) return;
    if (!r.ok) {
      _say(labErrorText(r.error, ar), false);
      return;
    }
    _say(context.t('بدأ تحليل ${b.id}.', 'Processing started for ${b.id}.'), true);
    _reload();
  }

  void _openResults(LabBooking b) {
    pushIn(context, LabResultEntryScreen(bookingId: b.id));
  }

  void _openReport(LabResult r) {
    pushIn(context, LabReportScreen(reportId: r.id));
  }

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return PageFrame(
      child: BlocBuilder<LoadCubit<LabSnapshot>, Load<LabSnapshot>>(
        builder: (context, load) {
          if (load.isLoading) {
            return ListView(padding: screenPad, children: const [SkeletonList(count: 4)]);
          }
          if (load.isError) {
            return ErrorView(error: load.error, onRetry: () => context.read<LoadCubit<LabSnapshot>>().load());
          }
          final s = load.data!;
          final rows = s.view(_view, query: _search.text);

          return ListView(padding: screenPad, children: [
            if (widget.asPushed)
              AppTopBar(title: context.t('حجوزات المعمل', 'Lab bookings'))
            else
              Padding(
                padding: const EdgeInsets.only(top: T.s400, bottom: T.s200),
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(context.t('حجوزات المعمل', 'Lab bookings'), style: AppText.titlePage(ar)),
                  const SizedBox(height: 2),
                  Text(
                      context.t(
                          'حجوزات معملك. مكتب الاستقبال يؤكد وينقل ويسجل الحضور؛ وأنت تسحب العينات وتدخل النتائج.',
                          'Bookings at your laboratory. The front desk confirms, moves and checks in bookings; you collect specimens and enter results.'),
                      style: AppText.helper(ar)),
                ]),
              ),
            if (load.demo) const DemoBadge(),
            if (_notice != null) ...[
              StatusBanner(
                  kind: _noticeOk ? BannerKind.success : BannerKind.error, title: _notice!),
              Align(
                alignment: AlignmentDirectional.centerEnd,
                child: MiniButton(context.t('إخفاء', 'Dismiss'),
                    kind: MiniButtonKind.ghost, onTap: () => setState(() => _notice = null)),
              ),
              const SizedBox(height: T.s200),
            ],
            UnderlineTabs(
              labels: [
                for (final v in _views)
                  v == 'all'
                      ? _label(context, v)
                      : '${_label(context, v)} ${s.view(v).length}',
              ],
              index: _views.indexOf(_view),
              onChanged: (i) => setState(() => _view = _views[i]),
            ),
            const SizedBox(height: T.s400),
            AppTextField(
              controller: _search,
              label: context.t('بحث', 'Search'),
              helper: context.t('المريض أو المرجع أو التحليل أو الباركود',
                  'Patient, reference, test or barcode'),
              onChanged: (_) => setState(() {}),
            ),
            const SizedBox(height: T.s400),
            if (rows.isEmpty)
              EmptyState(
                icon: Icons.science_outlined,
                title: context.t('لا توجد حجوزات في هذا العرض.', 'No bookings in this view.'),
              )
            else
              for (final b in rows)
                LabBookingCard(
                  booking: b,
                  onTap: () => showLabBookingDetails(
                    context,
                    b,
                    snapshot: s,
                    onResult: _say,
                    onChanged: _reload,
                    onEnterResults: () => _openResults(b),
                    onOpenResult: () {
                      final r = s.activeResultFor(b.id);
                      if (r != null) _openReport(r);
                    },
                  ),
                  actions: _actions(context, s, b),
                ),
            const SizedBox(height: T.s400),
            NoteCard(
              tag: 'GAP-07',
              title: context.t('ما لا يشمله هذا العرض', 'What this demo leaves out'),
              body: context.t(
                  'الإحالات وزوار المعمل بدون موعد ليسوا جزءًا من هذا العرض. تأتي الحجوزات من تطبيق المريض ومن مكتب استقبال المعمل.',
                  'Referrals and lab walk-ins are not part of this demo. Bookings come from the patient app and the lab front desk.'),
            ),
            const SizedBox(height: T.s600),
          ]);
        },
      ),
    );
  }

  List<Widget> _actions(BuildContext context, LabSnapshot s, LabBooking b) {
    final ar = context.isAr;
    final report = s.activeResultFor(b.id);
    final sp = b.specimenStatus;
    return [
      if (b.status == LabApptStatus.checkedIn && sp == SpecimenStatus.awaiting)
        MiniButton(context.t('سحب العينة', 'Collect specimen'),
            kind: MiniButtonKind.primary,
            onTap: () async {
              final msg = await showCollectSheet(context, b);
              if (msg != null) {
                _say(msg, true);
                _reload();
              }
            }),
      if (sp == SpecimenStatus.collected && report == null)
        MiniButton(context.t('بدء التحليل', 'Start processing'), onTap: () => _startProcessing(b)),
      if ((sp == SpecimenStatus.collected || sp == SpecimenStatus.inProgress) && report == null)
        MiniButton(context.t('إدخال النتائج', 'Enter results'),
            kind: MiniButtonKind.primary, onTap: () => _openResults(b)),
      if (report != null)
        MiniButton(context.t('فتح النتيجة', 'Open result'), onTap: () => _openReport(report)),
      MiniButton(context.t('التفاصيل', 'Details'),
          onTap: () => showLabBookingDetails(
                context,
                b,
                snapshot: s,
                onResult: _say,
                onChanged: _reload,
                onEnterResults: () => _openResults(b),
                onOpenResult: () {
                  final r = s.activeResultFor(b.id);
                  if (r != null) _openReport(r);
                },
              )),
      if (b.status == LabApptStatus.confirmed)
        Text(context.t('بانتظار تسجيل الحضور في الاستقبال',
                'Waiting for check-in at the front desk'),
            style: AppText.helper(ar)),
      if (b.status == LabApptStatus.pending)
        Text(context.t('طلب · يؤكده مكتب الاستقبال', 'Request · the front desk confirms it'),
            style: AppText.helper(ar)),
    ];
  }
}
