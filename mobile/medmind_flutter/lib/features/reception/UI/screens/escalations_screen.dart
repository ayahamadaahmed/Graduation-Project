import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/state/load_cubit.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/util/fmt.dart';
import '../../../../core/widgets/kit.dart';
import '../../../../core/widgets/status_banner.dart';
import '../../data/reception_models.dart';
import '../../data/reception_repository.dart';
import '../widgets/desk_kit.dart';
import 'desk_dialogs.dart';

enum _EscView { active, resolved, all }

/// Escalations patients sent to this desk from the assistant. The queue is
/// shared demo data: status changes show on the patient's side, and nothing
/// is sent to a real system.
class EscalationsScreen extends StatefulWidget {
  const EscalationsScreen({super.key, this.asPushed = false});
  final bool asPushed;
  @override
  State<EscalationsScreen> createState() => _EscalationsScreenState();
}

class _EscalationsScreenState extends State<EscalationsScreen> {
  _EscView _view = _EscView.active;
  String? _notice;
  bool _noticeOk = true;

  void _say(String message, bool ok) => setState(() {
        _notice = message;
        _noticeOk = ok;
      });

  void _reload() => context.read<LoadCubit<DeskSnapshot>>().load(silent: true);

  Future<void> _assign(DeskEscalation e) async {
    final r = await context.read<ReceptionRepository>().assignEscalation(e.ref);
    if (!mounted) return;
    if (!r.ok) {
      _say(deskErrorText(r.error, context.isAr), false);
      return;
    }
    _say(context.t('${e.ref} أُسند إليك.', '${e.ref} assigned to you.'), true);
    _reload();
  }

  Future<void> _resolve(DeskEscalation e) async {
    final msg = await showResolveDialog(context, e);
    if (msg != null) {
      _say(msg, true);
      _reload();
    }
  }

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return PageFrame(
      child: BlocBuilder<LoadCubit<DeskSnapshot>, Load<DeskSnapshot>>(
        builder: (context, load) {
          if (load.isLoading) {
            return ListView(padding: screenPad, children: const [SkeletonList(count: 3)]);
          }
          if (load.isError) {
            return ErrorView(error: load.error, onRetry: () => context.read<LoadCubit<DeskSnapshot>>().load());
          }
          final s = load.data!;
          final queue = s.escalations;
          final active = queue.where((e) => e.isActive).length;
          final rows = _view == _EscView.active
              ? queue.where((e) => e.isActive).toList()
              : _view == _EscView.resolved
                  ? queue.where((e) => !e.isActive).toList()
                  : queue;

          return ListView(padding: screenPad, children: [
            if (widget.asPushed)
              AppTopBar(title: context.t('التصعيدات', 'Escalations'))
            else
              Padding(
                padding: const EdgeInsets.only(top: T.s400, bottom: T.s200),
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(context.t('التصعيدات', 'Escalations'), style: AppText.titlePage(ar)),
                  const SizedBox(height: 2),
                  Text(
                      context.t('طلبات أرسلها المرضى من المساعد إلى مكتب الاستقبال.',
                          'Front-desk requests patients sent from the assistant.'),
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
            NoteCard(
              tag: context.t('خارج الإصدار الأول', 'V1 exclusion'),
              title: context.t('نموذج أولي خارج نطاق الإصدار الأول', 'Prototype outside V1 scope'),
              body: context.t(
                  'المحادثة الآلية ليست جزءًا من الإصدار الأول من MedMind. هذه القائمة بيانات عرض مشتركة: تظهر هنا الطلبات التي يرسلها المريض من المساعد، وتظهر تغييرات الحالة لدى المريض. لا تُرسل أي رسالة أو مكالمة أو إشعار.',
                  'AI chat is not part of MedMind V1. This queue is shared demo data: requests a patient sends from the assistant appear here, and status changes show on the patient’s side. No message, call or notification is sent.'),
            ),
            const SizedBox(height: T.s400),
            Row(children: [
              Expanded(
                child: Text(
                    context.t('المراحل: مفتوح ← مُسند ← تم الحل',
                        'Lifecycle: Open → Assigned → Resolved'),
                    style: AppText.helper(ar)),
              ),
            ]),
            const SizedBox(height: T.s300),
            SizedBox(
              height: 44,
              child: ListView(scrollDirection: Axis.horizontal, children: [
                Pill(context.t('نشطة ($active)', 'Active ($active)'),
                    selected: _view == _EscView.active,
                    onTap: () => setState(() => _view = _EscView.active)),
                const SizedBox(width: T.s200),
                Pill(context.t('تم حلها', 'Resolved'),
                    selected: _view == _EscView.resolved,
                    onTap: () => setState(() => _view = _EscView.resolved)),
                const SizedBox(width: T.s200),
                Pill(context.t('الكل', 'All'),
                    selected: _view == _EscView.all,
                    onTap: () => setState(() => _view = _EscView.all)),
              ]),
            ),
            const SizedBox(height: T.s400),
            if (rows.isEmpty)
              EmptyState(
                icon: Icons.forum_outlined,
                title: _view == _EscView.active
                    ? context.t('لا توجد طلبات نشطة لهذه المنشأة',
                        'No active requests for this facility')
                    : context.t('لا توجد طلبات لعرضها', 'No requests to show'),
              )
            else
              for (final e in rows)
                EscalationCard(
                  escalation: e,
                  onTap: () => _details(s, e),
                  actions: [
                    MiniButton(context.t('عرض', 'View'), onTap: () => _details(s, e)),
                    if (e.status == EscStatus.open)
                      MiniButton(context.t('إسناد إليّ', 'Assign to me'),
                          kind: MiniButtonKind.primary, onTap: () => _assign(e)),
                    if (e.status == EscStatus.assigned)
                      MiniButton(context.t('حل', 'Resolve'),
                          kind: MiniButtonKind.primary, onTap: () => _resolve(e)),
                  ],
                ),
            const SizedBox(height: T.s600),
          ]);
        },
      ),
    );
  }

  void _details(DeskSnapshot s, DeskEscalation e) {
    showAppSheet<void>(
      context,
      title: context.t('الطلب ${e.ref}', 'Request ${e.ref}'),
      builder: (c) {
        final ar = c.isAr;
        final bookings = s.appointments
            .where((a) =>
                a.patientId == e.patientId &&
                (a.status == DeskStatus.pending || a.status == DeskStatus.confirmed))
            .toList();
        return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Row(children: [escStatusPill(c, e.status), const Spacer(), Text(e.ref, style: AppText.value())]),
          const SizedBox(height: T.s300),
          KvBlock(c.t('المريض', 'Patient'), '${e.patientName} · ${e.patientId}'),
          KvBlock(c.t('الموضوع', 'Topic'), escTopicLabel(e.topic, ar)),
          KvBlock(c.t('ملاحظة المريض', 'Patient note'), e.note),
          KvBlock(c.t('القناة', 'Channel'), c.t('المساعد التجريبي', 'Demo assistant')),
          KvBlock(c.t('وصل', 'Received'),
              '${Fmt.dayMonth(e.receivedAt, ar)} · ${_hm(e.receivedAt)}'),
          if (e.assignee != null) KvBlock(c.t('المسؤول', 'Assignee'), e.assignee!),
          if (e.resolution != null) KvBlock(c.t('الحل', 'Resolution'), e.resolution!),
          const SizedBox(height: T.s200),
          Text(c.t('المحادثة والسجل الطبي للمريض غير مشتركة مع مكتب الاستقبال.',
              'The conversation and the patient’s medical record are not shared with the front desk.'),
              style: AppText.helper(ar)),
          const SizedBox(height: T.s400),
          Text(c.t('حجوزات المريض القادمة هنا', 'This patient’s upcoming bookings here'),
              style: AppText.labelM(ar)),
          const SizedBox(height: T.s200),
          if (bookings.isEmpty)
            Text(c.t('لا توجد حجوزات قادمة.', 'No upcoming bookings.'), style: AppText.helper(ar))
          else
            for (final a in bookings)
              Padding(
                padding: const EdgeInsets.only(bottom: T.s200),
                child: Row(children: [
                  Expanded(
                    child: Text('${a.id} · ${Fmt.dayMonth(a.date, ar)} ${a.time}',
                        style: AppText.bodyS(ar, T.textPrimary)),
                  ),
                  deskStatusPill(c, a.status),
                ]),
              ),
          const SizedBox(height: T.s200),
          Text(c.t('لنقل زيارة أو إلغائها افتح الحجز واستخدم «تغيير الموعد» أو «إلغاء». حل هذا الطلب لا يغيّر أي موعد.',
              'To move or cancel a visit, open the booking and use Reschedule or Cancel. Resolving this request does not change any appointment.'),
              style: AppText.helper(ar)),
          const SizedBox(height: T.s400),
          Text(c.t('السجل', 'History'), style: AppText.labelM(ar)),
          const SizedBox(height: T.s200),
          for (final h in e.history)
            Padding(
              padding: const EdgeInsets.only(bottom: 6),
              child: Text(
                '${escStatusLabel(h.status, ar)} · ${Fmt.dayMonth(h.at, ar)} ${_hm(h.at)} · ${h.by}'
                '${h.note == null ? '' : ' — ${h.note}'}',
                style: AppText.helper(ar),
              ),
            ),
          const SizedBox(height: T.s400),
          Wrap(spacing: T.s200, runSpacing: T.s200, children: [
            if (e.status == EscStatus.open)
              MiniButton(c.t('إسناد إليّ', 'Assign to me'),
                  kind: MiniButtonKind.primary,
                  onTap: () {
                    Navigator.pop(c);
                    _assign(e);
                  }),
            if (e.status == EscStatus.assigned)
              MiniButton(c.t('حل', 'Resolve'),
                  kind: MiniButtonKind.primary,
                  onTap: () {
                    Navigator.pop(c);
                    _resolve(e);
                  }),
            MiniButton(c.t('إغلاق', 'Close'), onTap: () => Navigator.pop(c)),
          ]),
        ]);
      },
    );
  }

  static String _hm(DateTime d) =>
      '${d.hour.toString().padLeft(2, '0')}:${d.minute.toString().padLeft(2, '0')}';
}
