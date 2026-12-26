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
import '../../data/reception_models.dart';
import '../widgets/desk_kit.dart';
import 'desk_dialogs.dart';
import 'escalations_screen.dart';
import 'requests_screen.dart';

/// F-01 · the front desk's day. Every figure comes from the demo desk state
/// for this facility: pending requests, the desk day's bookings and arrivals,
/// walk-ins and the assistant escalations. The day worklist and the check-in /
/// complete steps need GAP-07 / GAP-08, so this board runs on sample data.
class DeskHomeScreen extends StatefulWidget {
  const DeskHomeScreen({super.key});
  @override
  State<DeskHomeScreen> createState() => _DeskHomeScreenState();
}

class _DeskHomeScreenState extends State<DeskHomeScreen> {
  final _search = TextEditingController();
  DateTime? _day;
  DeskStatus? _status;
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

  void _reload() => context.read<LoadCubit<DeskSnapshot>>().load(silent: true);

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return PageFrame(
      child: BlocBuilder<LoadCubit<DeskSnapshot>, Load<DeskSnapshot>>(
        builder: (context, load) {
          if (load.isLoading) {
            return ListView(padding: screenPad, children: const [SkeletonList(count: 4)]);
          }
          if (load.isError) {
            return ErrorView(error: load.error, onRetry: () => context.read<LoadCubit<DeskSnapshot>>().load());
          }
          final s = load.data!;
          final day = _day ?? s.deskDay;
          final rows = s.onDay(day).where((a) {
            if (_status != null && a.status != _status) return false;
            final q = _search.text.trim().toLowerCase();
            if (q.isEmpty) return true;
            return [a.id, a.encounter, a.patientId, a.patientName, a.patientPhone]
                .any((x) => x.toLowerCase().contains(q));
          }).toList();
          final bookings = s.onDay(day).where((a) => a.status != DeskStatus.cancelled).length;
          final activeEsc = s.activeEscalations.length;

          return ListView(padding: screenPad, children: [
            Padding(
              padding: const EdgeInsets.only(top: T.s400, bottom: T.s200),
              child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Expanded(
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text(context.t('الاستقبال', 'Front desk'), style: AppText.titlePage(ar)),
                    const SizedBox(height: 2),
                    Text(
                      '${Fmt.dayLong(day, ar)} · ${s.branches.first}',
                      style: AppText.helper(ar),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                    ),
                  ]),
                ),
                RoundIconButton(Icons.person_add_alt_1,
                    label: context.t('تسجيل زائر بدون موعد', 'Register walk-in'),
                    onTap: () async {
                      final msg = await showWalkInSheet(context, s);
                      if (msg != null) {
                        _say(msg, true);
                        _reload();
                      }
                    }),
              ]),
            ),
            if (load.demo) const DemoBadge(),
            if (_notice != null) ...[
              StatusBanner(
                kind: _noticeOk ? BannerKind.success : BannerKind.error,
                title: _notice!,
              ),
              Align(
                alignment: AlignmentDirectional.centerEnd,
                child: MiniButton(context.t('إخفاء', 'Dismiss'),
                    kind: MiniButtonKind.ghost,
                    onTap: () => setState(() => _notice = null)),
              ),
              const SizedBox(height: T.s200),
            ],
            SizedBox(
              height: 96,
              child: ListView(
                scrollDirection: Axis.horizontal,
                children: [
                  StatTile(
                    label: context.t('طلبات معلقة (كل التواريخ)', 'Pending requests (all dates)'),
                    count: s.pendingCount,
                    due: s.pendingCount > 0,
                    onTap: () => pushIn(
                        context, const RequestsScreen(initialView: DeskQueueView.pending, asPushed: true)),
                  ),
                  const SizedBox(width: T.s200),
                  StatTile(
                    label: context.t('مؤكد · لم يحضر بعد', 'Confirmed · not arrived'),
                    count: s.confirmedNotArrived,
                    selected: _status == DeskStatus.confirmed,
                    onTap: () => setState(() {
                      _day = s.deskDay;
                      _status = _status == DeskStatus.confirmed ? null : DeskStatus.confirmed;
                    }),
                  ),
                  const SizedBox(width: T.s200),
                  StatTile(
                    label: context.t('تم الحضور · ينتظر', 'Checked in · waiting'),
                    count: s.waitingNow,
                    selected: _status == DeskStatus.checkedIn,
                    onTap: () => setState(() {
                      _day = s.deskDay;
                      _status = _status == DeskStatus.checkedIn ? null : DeskStatus.checkedIn;
                    }),
                  ),
                  const SizedBox(width: T.s200),
                  StatTile(
                    label: context.t('مكتمل', 'Completed'),
                    count: s.completedToday,
                    selected: _status == DeskStatus.completed,
                    onTap: () => setState(() {
                      _day = s.deskDay;
                      _status = _status == DeskStatus.completed ? null : DeskStatus.completed;
                    }),
                  ),
                  const SizedBox(width: T.s200),
                  StatTile(
                    label: context.t('بدون موعد', 'Walk-ins'),
                    count: s.walkInsToday,
                  ),
                ],
              ),
            ),
            const SizedBox(height: T.s300),
            AppCard(
              onTap: () => pushIn(context, const EscalationsScreen(asPushed: true)),
              child: Row(children: [
                Icon(Icons.forum_outlined,
                    size: 20, color: activeEsc > 0 ? T.terra700 : T.textTertiary),
                const SizedBox(width: T.s300),
                Expanded(
                  child: Text(
                    activeEsc == 0
                        ? context.t('لا توجد تصعيدات نشطة لهذه المنشأة.',
                            'No active escalations for this facility.')
                        : activeEsc == 1
                            ? context.t('تصعيد واحد بانتظار المساعدة', '1 escalation needs assistance')
                            : context.t('$activeEsc تصعيدات بانتظار المساعدة',
                                '$activeEsc escalations need assistance'),
                    style: AppText.bodyS(ar, T.textPrimary),
                  ),
                ),
                if (activeEsc > 0)
                  StatusPill('$activeEsc', tone: Tone.warning)
                else
                  const Icon(Icons.chevron_left, size: 18, color: T.textTertiary),
              ]),
            ),
            if (s.pendingCount > 0) ...[
              const SizedBox(height: T.s300),
              StatusBanner(
                kind: BannerKind.info,
                title: context.t('طلبات حجز بانتظار التأكيد', 'Booking requests waiting for confirmation'),
                body: context.t(
                    '${s.pendingCount} طلب من تطبيق المريض (بيانات تجريبية).',
                    '${s.pendingCount} request(s) from the patient app (demo data).'),
              ),
              Align(
                alignment: AlignmentDirectional.centerStart,
                child: Padding(
                  padding: const EdgeInsets.only(top: T.s200),
                  child: MiniButton(context.t('فتح قائمة الطلبات', 'Open the request queue'),
                      kind: MiniButtonKind.primary,
                      onTap: () => pushIn(
                          context, const RequestsScreen(initialView: DeskQueueView.pending, asPushed: true))),
                ),
              ),
            ],
            const SizedBox(height: T.s500),
            Row(children: [
              Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(
                    day == s.deskDay
                        ? context.t('حجوزات يوم المكتب', "Desk day's bookings")
                        : context.t('الحجوزات', 'Bookings'),
                    style: AppText.titleSection(ar),
                  ),
                  const SizedBox(height: 2),
                  Text(
                    '${Fmt.dayMonth(day, ar)} · ${context.t('$bookings حجز', '$bookings bookings')}',
                    style: AppText.helper(ar),
                  ),
                ]),
              ),
            ]),
            const SizedBox(height: T.s300),
            DeskDayBar(day: day, today: s.today, onChanged: (d) => setState(() => _day = d)),
            if (Fmt.iso(s.deskDay) != Fmt.iso(s.today))
              Padding(
                padding: const EdgeInsets.only(top: T.s200),
                child: Text(
                    context.t(
                        'العيادة مغلقة اليوم؛ يوم المكتب هو ${Fmt.dayLong(s.deskDay, ar)}، والحضور يُسجّل فيه فقط.',
                        'The clinic is closed today; the desk day is ${Fmt.dayLong(s.deskDay, ar)}, and check-in is accepted that day only.'),
                    style: AppText.helper(ar)),
              ),
            const SizedBox(height: T.s300),
            AppTextField(
              controller: _search,
              label: context.t('البحث عن مريض', 'Search patient'),
              onChanged: (_) => setState(() {}),
            ),
            const SizedBox(height: T.s300),
            SizedBox(
              height: 44,
              child: ListView(
                scrollDirection: Axis.horizontal,
                children: [
                  Pill(context.t('كل الحالات', 'All statuses'),
                      selected: _status == null, onTap: () => setState(() => _status = null)),
                  for (final st in DeskStatus.values) ...[
                    const SizedBox(width: T.s200),
                    Pill(deskStatusLabel(st, ar),
                        selected: _status == st,
                        onTap: () => setState(() => _status = _status == st ? null : st)),
                  ],
                ],
              ),
            ),
            const SizedBox(height: T.s400),
            if (rows.isEmpty)
              EmptyState(
                icon: Icons.event_available_outlined,
                title: s.onDay(day).isEmpty
                    ? context.t('لا توجد حجوزات في هذا اليوم.', 'No bookings on this day.')
                    : context.t('لا توجد حجوزات تطابق هذه الفلاتر.',
                        'No bookings match these filters.'),
                actions: [
                  if (s.onDay(day).isNotEmpty)
                    MiniButton(context.t('مسح الفلاتر', 'Clear filters'),
                        onTap: () => setState(() {
                              _status = null;
                              _search.clear();
                            })),
                ],
              )
            else
              for (final a in rows)
                DeskAppointmentCard(
                  appointment: a,
                  onTap: () => showDeskDetails(context, a, onChanged: _reload, onResult: _say),
                  actions: [
                    DeskActions(
                      appointment: a,
                      onResult: _say,
                      onChanged: _reload,
                      onDetails: () => showDeskDetails(context, a, onChanged: _reload, onResult: _say),
                    ),
                  ],
                ),
            const SizedBox(height: T.s400),
            NoteCard(
              tag: 'GAP-07 · GAP-08',
              title: context.t('قائمة اليوم وتغييرات الحالة', 'Day worklist and status changes'),
              body: context.t(
                  'لا يوجد في الخادم بعد قائمة يومية لمكتب الاستقبال ولا واجهة لتسجيل الحضور أو الإنهاء. تعمل هذه اللوحة على بيانات نموذجية، ويُتحقق من كل تغيير وفق قواعد الدور والحالة داخل التطبيق فقط.',
                  'The backend has no front-desk day list and no check-in / complete contract yet. This board runs on sample data, and every change is checked against the role and status rules inside the app only.'),
            ),
            const SizedBox(height: T.s600),
          ]);
        },
      ),
    );
  }
}
