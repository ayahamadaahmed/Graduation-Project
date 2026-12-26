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

/// The six queue views of the web front desk.
enum DeskQueueView { pending, confirmed, checkedIn, completed, cancelled, all }

extension DeskQueueViewX on DeskQueueView {
  DeskStatus? get status {
    switch (this) {
      case DeskQueueView.pending:
        return DeskStatus.pending;
      case DeskQueueView.confirmed:
        return DeskStatus.confirmed;
      case DeskQueueView.checkedIn:
        return DeskStatus.checkedIn;
      case DeskQueueView.completed:
        return DeskStatus.completed;
      case DeskQueueView.cancelled:
        return DeskStatus.cancelled;
      case DeskQueueView.all:
        return null;
    }
  }

  String label(bool ar) {
    switch (this) {
      case DeskQueueView.pending:
        return ar ? 'معلق' : 'Pending';
      case DeskQueueView.confirmed:
        return ar ? 'مؤكد' : 'Confirmed';
      case DeskQueueView.checkedIn:
        return ar ? 'تم الحضور' : 'Checked in';
      case DeskQueueView.completed:
        return ar ? 'مكتمل' : 'Completed';
      case DeskQueueView.cancelled:
        return ar ? 'ملغي' : 'Cancelled';
      case DeskQueueView.all:
        return ar ? 'الكل' : 'All';
    }
  }
}

/// Appointment requests and bookings: the desk's queue across all dates, so a
/// pending request is never hidden behind a day.
class RequestsScreen extends StatefulWidget {
  const RequestsScreen({
    super.key,
    this.initialView = DeskQueueView.pending,
    this.asPushed = false,
  });

  final DeskQueueView initialView;

  /// True when the screen was pushed over the home tab (shows a back arrow).
  final bool asPushed;

  @override
  State<RequestsScreen> createState() => _RequestsScreenState();
}

class _RequestsScreenState extends State<RequestsScreen> {
  final _search = TextEditingController();
  late DeskQueueView _view = widget.initialView;
  DateTime? _date;
  String _doctorId = '';
  bool _includePast = false;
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

  Future<void> _pickDate() async {
    final now = DateTime.now();
    final picked = await showDatePicker(
      context: context,
      initialDate: _date ?? now,
      firstDate: DateTime(now.year - 1),
      lastDate: DateTime(now.year + 1),
      helpText: context.t('اختر يومًا', 'Choose a day'),
    );
    if (picked != null) setState(() => _date = picked);
  }

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final hasFilters = _search.text.trim().isNotEmpty || _date != null || _doctorId.isNotEmpty;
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
          final rows = s.queue(
            _view.status,
            query: _search.text,
            date: _date,
            doctorId: _doctorId,
            includePast: _includePast || _view != DeskQueueView.pending,
          );
          int countOf(DeskQueueView v) => s.queue(v.status,
                  includePast: _includePast || v != DeskQueueView.pending)
              .length;

          return ListView(padding: screenPad, children: [
            if (widget.asPushed)
              AppTopBar(title: context.t('المواعيد والطلبات', 'Appointments & requests'))
            else
              Padding(
                padding: const EdgeInsets.only(top: T.s400, bottom: T.s200),
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(context.t('المواعيد والطلبات', 'Appointments & requests'),
                      style: AppText.titlePage(ar)),
                  const SizedBox(height: 2),
                  Text(context.t('طلبات الحجز والمواعيد لهذه المنشأة. بيانات إدارية فقط.',
                      'Booking requests and appointments for this facility. Administrative details only.'),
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
                for (final v in DeskQueueView.values)
                  v == DeskQueueView.all ? v.label(ar) : '${v.label(ar)} ${countOf(v)}',
              ],
              index: DeskQueueView.values.indexOf(_view),
              onChanged: (i) => setState(() {
                _view = DeskQueueView.values[i];
                _notice = null;
              }),
            ),
            const SizedBox(height: T.s400),
            AppTextField(
              controller: _search,
              label: context.t('اسم المريض أو رقمه أو الهاتف أو المرجع',
                  'Patient name, ID, phone or reference'),
              onChanged: (_) => setState(() {}),
            ),
            const SizedBox(height: T.s300),
            Row(children: [
              Expanded(
                child: InkWell(
                  onTap: _pickDate,
                  child: Container(
                    padding: const EdgeInsets.symmetric(horizontal: T.s300, vertical: T.s300),
                    decoration: BoxDecoration(
                      color: T.surface,
                      borderRadius: BorderRadius.circular(T.rM),
                      border: Border.all(color: T.borderInput),
                    ),
                    child: Row(children: [
                      const Icon(Icons.event_outlined, size: 18, color: T.textSecondary),
                      const SizedBox(width: T.s200),
                      Expanded(
                        child: Text(
                          _date == null
                              ? context.t('كل التواريخ', 'All dates')
                              : Fmt.dayMonth(_date!, ar),
                          style: AppText.bodyS(ar, T.textPrimary),
                        ),
                      ),
                      if (_date != null)
                        InkWell(
                          onTap: () => setState(() => _date = null),
                          child: const Icon(Icons.close, size: 16, color: T.textTertiary),
                        ),
                    ]),
                  ),
                ),
              ),
              const SizedBox(width: T.s200),
              Expanded(
                child: DropdownButtonFormField<String>(
                  initialValue: _doctorId,
                  isExpanded: true,
                  decoration: InputDecoration(
                    filled: true,
                    fillColor: T.surface,
                    contentPadding:
                        const EdgeInsets.symmetric(horizontal: T.s300, vertical: T.s300),
                    enabledBorder: OutlineInputBorder(
                      borderRadius: BorderRadius.circular(T.rM),
                      borderSide: const BorderSide(color: T.borderInput),
                    ),
                    focusedBorder: OutlineInputBorder(
                      borderRadius: BorderRadius.circular(T.rM),
                      borderSide: const BorderSide(color: T.focusRing, width: 2),
                    ),
                  ),
                  items: [
                    DropdownMenuItem(
                        value: '',
                        child: Text(context.t('كل الأطباء', 'All doctors'),
                            style: AppText.bodyS(ar, T.textPrimary))),
                    for (final d in s.doctors)
                      DropdownMenuItem(
                          value: d.id,
                          child: Text(d.name, style: AppText.bodyS(ar, T.textPrimary))),
                  ],
                  onChanged: (v) => setState(() => _doctorId = v ?? ''),
                ),
              ),
            ]),
            const SizedBox(height: T.s200),
            Row(children: [
              Expanded(
                child: Text(context.t('تضمين التواريخ السابقة', 'Include past dates'),
                    style: AppText.bodyS(ar)),
              ),
              AppSwitch(
                value: _includePast,
                onChanged: (v) => setState(() => _includePast = v),
              ),
            ]),
            if (hasFilters)
              Align(
                alignment: AlignmentDirectional.centerStart,
                child: MiniButton(context.t('مسح الفلاتر', 'Clear filters'), onTap: () {
                  setState(() {
                    _search.clear();
                    _date = null;
                    _doctorId = '';
                  });
                }),
              ),
            const SizedBox(height: T.s300),
            Text(
              context.t('${rows.length} نتيجة', '${rows.length} result(s)'),
              style: AppText.helper(ar),
            ),
            const SizedBox(height: T.s300),
            if (rows.isEmpty)
              EmptyState(
                icon: Icons.inbox_outlined,
                title: hasFilters
                    ? context.t('لا شيء يطابق هذه الفلاتر.', 'Nothing matches these filters.')
                    : context.t('لا توجد حجوزات في هذا العرض.', 'No bookings in this view.'),
                actions: [
                  if (hasFilters)
                    MiniButton(context.t('مسح الفلاتر', 'Clear filters'), onTap: () {
                      setState(() {
                        _search.clear();
                        _date = null;
                        _doctorId = '';
                      });
                    }),
                ],
              )
            else
              for (final a in rows)
                DeskAppointmentCard(
                  appointment: a,
                  showDate: true,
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
              tag: 'GAP-01 · GAP-07',
              title: context.t('قائمة تجريبية محلية', 'Local demo queue'),
              body: context.t(
                  'الطلبات تأتي من تطبيق المريض ضمن بيانات التطبيق التجريبية. التأكيد أو النقل أو الإلغاء يحدّث ما يراه المريض والطبيب هنا فقط — لا تُرسل رسائل أو إشعارات، ولا يصل شيء إلى نظام مقدم خدمة حقيقي.',
                  'Requests come from the patient app in this app’s demo data. Confirming, moving or cancelling updates the patient’s and doctor’s views here only — no message or notification is sent, and nothing reaches a real provider system.'),
            ),
            const SizedBox(height: T.s600),
          ]);
        },
      ),
    );
  }
}
