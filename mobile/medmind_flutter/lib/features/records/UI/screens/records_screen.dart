import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/state/load_cubit.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/util/fmt.dart';
import '../../../../core/widgets/focus_panel.dart';
import '../../../../core/widgets/kit.dart';
import '../../../auth/state/auth_bloc.dart';
import '../../data/records_models.dart';
import '../../data/records_repository.dart';
import 'record_details.dart';

IconData kindIcon(RecordKind k) {
  switch (k) {
    case RecordKind.lab: return Icons.science_outlined;
    case RecordKind.imaging: return Icons.image_outlined;
    case RecordKind.note: return Icons.description_outlined;
    case RecordKind.visit: return Icons.local_hospital_outlined;
    case RecordKind.other: return Icons.insert_drive_file_outlined;
  }
}

void openRecord(BuildContext c, RecordItem r) {
  switch (r.kind) {
    case RecordKind.lab:
    case RecordKind.imaging:
      pushIn(c, ReportDetailScreen(id: r.reportId ?? r.id));
      break;
    case RecordKind.note:
      pushIn(c, ClinicalNoteScreen(id: r.id));
      break;
    default:
      pushIn(c, VisitEventScreen(id: r.id));
  }
}

class RecordRow extends StatelessWidget {
  const RecordRow({super.key, required this.r});
  final RecordItem r;
  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final sub = [if (r.provider.isNotEmpty) r.provider, if (r.date != null) Fmt.dayMonth(r.date!, ar)].join(' · ');
    return NavRow(
      title: r.title, subtitle: sub, icon: kindIcon(r.kind), onTap: () => openRecord(context, r),
      trailing: r.amended ? StatusPill(context.t('مُعدَّل', 'Amended'), tone: Tone.warning) : null,
    );
  }
}

/// P-29 Records timeline and P-29-locked (identity not verified).
class RecordsScreen extends StatelessWidget {
  const RecordsScreen({super.key});
  @override
  Widget build(BuildContext context) {
    final verified = context.watch<AuthBloc>().state.patient?.identityState == 'identity_verified';
    if (!verified) return const _Locked();
    return BlocProvider(create: (c) => LoadCubit<List<RecordItem>>(() => c.read<RecordsRepository>().timeline()), child: const _Timeline());
  }
}

class _Locked extends StatelessWidget {
  const _Locked();
  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return PageFrame(
      child: ListView(padding: screenPad, children: [
        Padding(padding: const EdgeInsets.only(top: T.s400, bottom: T.s300), child: Text(context.t('سجلاتي', 'My records'), style: AppText.titlePage(ar))),
        FocusPanel(padding: const EdgeInsets.all(T.s500), child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          const Icon(Icons.lock_outline, color: T.terra300),
          const SizedBox(height: T.s300),
          Text(context.t('سجلاتك مقفلة حتى توثيق هويتك', 'Your records are locked until your identity is verified'), style: AppText.titleSection(ar, T.textOnFocusPrimary)),
          const SizedBox(height: T.s200),
          Text(context.t('لحماية بياناتك الطبية، تُفتح السجلات بعد التحقق من بطاقتك القومية في أي مكتب استقبال.', 'To protect your medical data, records open after your national ID is checked at any reception desk.'), style: AppText.bodyS(ar, T.textOnFocusSecondary)),
        ])),
        SectionTitle(context.t('ما الذي يُفتح بعد التوثيق', 'What opens after verification')),
        ListGroup(children: [
          NavRow(title: context.t('النتائج والتقارير', 'Results and reports'), icon: Icons.science_outlined, chevron: false),
          NavRow(title: context.t('الزيارات وملاحظات الطبيب', 'Visits and doctor notes'), icon: Icons.description_outlined, chevron: false),
          NavRow(title: context.t('الحجز من التطبيق', 'Booking in the app'), icon: Icons.calendar_today_outlined, chevron: false),
          NavRow(title: context.t('التنبيهات وجهات الاتصال للطوارئ', 'Alerts and emergency contacts'), icon: Icons.notifications_none, chevron: false),
        ]),
      ]),
    );
  }
}

class _Timeline extends StatefulWidget {
  const _Timeline();
  @override
  State<_Timeline> createState() => _TimelineState();
}

class _TimelineState extends State<_Timeline> {
  int _f = 0;
  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final load = context.watch<LoadCubit<List<RecordItem>>>().state;
    final filters = [(null, context.t('الكل', 'All')), (RecordKind.lab, context.t('التحاليل', 'Labs')), (RecordKind.imaging, context.t('الأشعة', 'Imaging')), (RecordKind.note, context.t('الملاحظات', 'Notes')), (RecordKind.visit, context.t('الزيارات', 'Visits'))];
    return PageFrame(
      child: ListView(padding: screenPad, children: [
        Padding(padding: const EdgeInsets.only(top: T.s400, bottom: T.s300), child: Row(children: [Expanded(child: Text(context.t('سجلاتي', 'My records'), style: AppText.titlePage(ar))), RoundIconButton(Icons.description_outlined, label: context.t('التقارير', 'Reports'), onTap: () => pushIn(context, const ReportsScreen()))])),
        Wrap(spacing: T.s200, runSpacing: T.s200, children: [for (var i = 0; i < filters.length; i++) Pill(filters[i].$2, selected: _f == i, onTap: () => setState(() => _f = i))]),
        const SizedBox(height: T.s400),
        LoadView<List<RecordItem>>(
          load: load, onRetry: () => context.read<LoadCubit<List<RecordItem>>>().load(),
          builder: (c, all) {
            final list = all.where((r) => filters[_f].$1 == null || r.kind == filters[_f].$1).toList();
            if (list.isEmpty) return EmptyState(icon: Icons.folder_open_outlined, title: c.t('لا سجلات بعد', 'No records yet'), body: c.t('ستظهر هنا النتائج والزيارات عندما يتيحها مقدم الخدمة.', 'Results and visits appear here once your provider releases them.'));
            final groups = <String, List<RecordItem>>{};
            for (final r in list) {
              groups.putIfAbsent(r.date == null ? '' : Fmt.monthYear(r.date!, ar), () => []).add(r);
            }
            return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              for (final e in groups.entries) ...[Padding(padding: const EdgeInsets.only(top: T.s300, bottom: T.s200), child: Text(e.key, style: AppText.helper(ar))), ListGroup(children: [for (final r in e.value) RecordRow(r: r)])],
            ]);
          },
        ),
      ]),
    );
  }
}

/// P-30 Reports.
class ReportsScreen extends StatelessWidget {
  const ReportsScreen({super.key});
  @override
  Widget build(BuildContext context) {
    return BlocProvider(
      create: (c) => LoadCubit<List<RecordItem>>(() => c.read<RecordsRepository>().reports()),
      child: Builder(builder: (context) => PageFrame(
        child: Column(children: [
          AppTopBar(title: context.t('التقارير', 'Reports')),
          Expanded(child: ListView(padding: screenPad, children: [
            LoadView<List<RecordItem>>(
              load: context.watch<LoadCubit<List<RecordItem>>>().state, onRetry: () => context.read<LoadCubit<List<RecordItem>>>().load(),
              builder: (c, l) => l.isEmpty ? EmptyState(icon: Icons.science_outlined, title: c.t('لا تقارير بعد', 'No reports yet')) : ListGroup(children: [for (final r in l) RecordRow(r: r)]),
            ),
          ])),
        ]),
      )),
    );
  }
}

/// P-35 Notifications.
class NotificationsScreen extends StatelessWidget {
  const NotificationsScreen({super.key});
  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return BlocProvider(
      create: (c) => LoadCubit<List<AppNotification>>(() => c.read<RecordsRepository>().notifications()),
      child: Builder(builder: (context) {
        final cubit = context.read<LoadCubit<List<AppNotification>>>();
        return PageFrame(
          child: Column(children: [
            AppTopBar(title: context.t('التنبيهات', 'Notifications')),
            Expanded(child: ListView(padding: screenPad, children: [
              LoadView<List<AppNotification>>(
                load: context.watch<LoadCubit<List<AppNotification>>>().state, onRetry: cubit.load,
                builder: (c, l) {
                  if (l.isEmpty) return EmptyState(icon: Icons.notifications_none, title: c.t('لا تنبيهات', 'No notifications'));
                  final repo = c.read<RecordsRepository>();
                  return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                    Align(alignment: AlignmentDirectional.centerStart, child: TextButton(onPressed: () async {
                      for (final n in l.where((n) => !n.read)) {
                        try { await repo.markRead(n.id); } catch (_) {}
                      }
                      cubit.load(silent: true);
                    }, child: Text(c.t('تعليم الكل كمقروء', 'Mark all as read'), style: AppText.labelM(ar, T.forest700)))),
                    ListGroup(children: [for (final n in l) NavRow(title: n.title.isEmpty ? n.body : n.title, subtitle: '${n.body.isNotEmpty && n.title.isNotEmpty ? '${n.body} · ' : ''}${n.createdAt == null ? '' : Fmt.ago(n.createdAt!, ar)}', trailing: n.read ? null : Container(width: 8, height: 8, decoration: const BoxDecoration(color: T.terra500, shape: BoxShape.circle)), chevron: false)]),
                  ]);
                },
              ),
            ])),
          ]),
        );
      }),
    );
  }
}
