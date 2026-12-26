import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'package:url_launcher/url_launcher.dart';

import '../../../../core/config/app_config.dart';
import '../../../../core/l10n/l10n.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/util/fmt.dart';
import '../../../../core/widgets/app_button.dart';
import '../../../../core/widgets/kit.dart';
import '../../../../core/widgets/status_banner.dart';
import '../../../auth/state/auth_bloc.dart';
import '../../../discovery/data/discovery_models.dart';
import '../../../discovery/data/discovery_repository.dart';
import '../../../shell/state/tab_cubit.dart';
import '../../../account/UI/screens/account_pages.dart';
import '../../data/appointment_models.dart';
import '../../state/appointments_cubit.dart';

/// Entry after a time is chosen.
/// - identity not verified -> P-22 gate.
/// - demo on -> P-21 review, P-23 confirmed (in-memory, labelled).
/// - demo off -> P-24 handoff: the backend has no patient booking API yet
///   (GAP-01), so the patient is sent to the front desk. Nothing is booked.
Future<void> startBooking(BuildContext context, BookingDraft draft, DiscoveryRepository repo) async {
  final verified = context.read<AuthBloc>().state.patient?.identityState == 'identity_verified';
  Branch? branch;
  if (draft.slot.providerId.isNotEmpty) {
    try {
      final bs = (await repo.branches(draft.slot.providerId)).data;
      branch = bs.where((b) => b.id == draft.slot.branchId).firstOrNull;
    } catch (_) {}
  }
  final d = BookingDraft(slot: draft.slot, doctor: draft.doctor, serviceAr: draft.serviceAr, serviceEn: draft.serviceEn, price: draft.price, minutes: draft.minutes, branch: branch, prepAr: draft.prepAr, prepEn: draft.prepEn);
  if (!context.mounted) return;
  if (!verified) return pushFull(context, EligibilityGateScreen(draft: d));
  if (AppConfig.useDemoData) return pushFull(context, ReviewBookingScreen(draft: d));
  return pushFull(context, HandoffScreen(draft: d));
}

Widget _summary(BuildContext context, BookingDraft d, {bool provider = true}) {
  final ar = context.isAr;
  return ListGroup(children: [
    if (provider) KvRow(context.t('مقدم الخدمة', 'Provider'), '${d.slot.providerName}'),
    KvRow(context.t('الفرع', 'Branch'), d.slot.branch(ar)),
    if (d.doctor != null) KvRow(context.t('الطبيب', 'Doctor'), '${d.doctor!.name(ar)} · ${d.doctor!.specialty(ar)}'),
    KvRow(context.t('الخدمة', 'Service'), '${d.service(ar)} · ${Fmt.minutes(d.minutes, ar)}'),
    KvRow(context.t('الموعد', 'When'), '${Fmt.dayLong(d.slot.date, ar)} · ${d.slot.start} (${context.t('القاهرة', 'Cairo')})'),
    KvRow(context.t('السعر', 'Price'), '${Fmt.money(d.price, ar)} · ${context.t('الدفع لدى مقدم الخدمة', 'pay at the provider')}'),
  ]);
}

/// P-21 Review and confirm (demo until GAP-01).
class ReviewBookingScreen extends StatefulWidget {
  const ReviewBookingScreen({super.key, required this.draft});
  final BookingDraft draft;
  @override
  State<ReviewBookingScreen> createState() => _ReviewState();
}

class _ReviewState extends State<ReviewBookingScreen> {
  final _notes = TextEditingController();
  bool _busy = false;
  String? _err;

  @override
  void dispose() {
    _notes.dispose();
    super.dispose();
  }

  Future<void> _confirm() async {
    setState(() { _busy = true; _err = null; });
    await Future<void>.delayed(const Duration(milliseconds: 500));
    if (!mounted) return;
    try {
      final a = context.read<AppointmentsCubit>().book(widget.draft, notes: _notes.text.trim().isEmpty ? null : _notes.text.trim());
      Navigator.of(context).pushReplacement(MaterialPageRoute(builder: (_) => BookingConfirmedScreen(appointment: a)));
    } catch (_) {
      setState(() { _busy = false; _err = context.t('تعذّر إكمال الحجز. حاول مرة أخرى.', "We couldn't complete the booking. Try again."); });
    }
  }

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final steps = [context.t('الخدمة', 'Service'), context.t('الموعد', 'Time'), context.t('المراجعة', 'Review')];
    return PageFrame(
      bottom: AppButton(label: context.t('تأكيد الحجز', 'Confirm booking'), loading: _busy, onPressed: _confirm),
      child: Column(children: [
        AppTopBar(title: context.t('مراجعة الحجز', 'Review booking')),
        Expanded(child: ListView(padding: screenPad, children: [
          const DemoBadge(),
          Row(children: [for (var i = 0; i < 3; i++) Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [Container(height: 3, margin: const EdgeInsetsDirectional.only(end: 6), color: T.forest700), const SizedBox(height: 4), Text(steps[i], style: AppText.labelS(ar, i == 2 ? T.textPrimary : T.textSecondary))]))]),
          const SizedBox(height: T.s400),
          if (_err != null) Padding(padding: const EdgeInsets.only(bottom: T.s300), child: StatusBanner(kind: BannerKind.error, title: _err!)),
          _summary(context, widget.draft),
          const SizedBox(height: T.s400),
          Text(context.t('ملاحظات للعيادة (اختياري)', 'Notes for the clinic (optional)'), style: AppText.labelM(ar)),
          const SizedBox(height: T.s200),
          TextField(controller: _notes, maxLength: 2000, maxLines: 3, style: AppText.input(ar), decoration: InputDecoration(hintText: context.t('مثلًا: متابعة بعد تحليل', 'e.g. follow-up after a test'), filled: true, fillColor: T.surface, border: OutlineInputBorder(borderRadius: BorderRadius.circular(T.rL), borderSide: const BorderSide(color: T.borderInput)))),
          AppCard(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [Text(context.t('سياسة الإلغاء', 'Cancellation policy'), style: AppText.heading(ar)), const SizedBox(height: 4), Text(context.t('يُعرض نص السياسة هنا كما يعتمده مقدم الخدمة.', "The provider's policy text is shown here."), style: AppText.bodyS(ar))])),
        ])),
      ]),
    );
  }
}

/// P-22 Booking eligibility gate: identity not yet verified.
class EligibilityGateScreen extends StatelessWidget {
  const EligibilityGateScreen({super.key, required this.draft});
  final BookingDraft draft;
  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return PageFrame(
      bottom: Column(mainAxisSize: MainAxisSize.min, children: [
        AppButton(label: context.t('كيف يتم التوثيق؟', 'How does verification work?'), onPressed: () {
          Navigator.of(context, rootNavigator: true).popUntil((r) => r.isFirst);
          context.read<TabCubit>().open(5, const IdentityScreen());
        }),
        const SizedBox(height: T.s200),
        AppButton(kind: AppButtonKind.secondary, label: context.t('تواصل مع الفرع للحجز', 'Contact the branch to book'), onPressed: () => Navigator.of(context).pushReplacement(MaterialPageRoute(builder: (_) => HandoffScreen(draft: draft)))),
      ]),
      child: Column(children: [
        const AppTopBar(),
        Expanded(child: ListView(padding: screenPad, children: [
          const SizedBox(height: T.s400),
          Center(child: Container(width: 72, height: 72, decoration: BoxDecoration(color: T.surface, shape: BoxShape.circle, border: Border.all(color: T.borderSubtle)), child: const Icon(Icons.badge_outlined, size: 32, color: T.forest700))),
          const SizedBox(height: T.s400),
          Text(context.t('وثّق هويتك لإكمال الحجز', 'Verify your identity to finish booking'), textAlign: TextAlign.center, style: AppText.titleSection(ar)),
          const SizedBox(height: T.s200),
          Text(context.t('الحجز من التطبيق متاح بعد توثيق هويتك مرة واحدة في أي مكتب استقبال على MedMind. لم يتم حجز أي شيء بعد.', 'Booking in the app opens once you verify your identity at any MedMind reception desk. Nothing has been booked yet.'), textAlign: TextAlign.center, style: AppText.bodyS(ar)),
          const SizedBox(height: T.s500),
          _summary(context, draft, provider: false),
        ])),
      ]),
    );
  }
}

/// P-23 Booking confirmed (demo until GAP-01).
class BookingConfirmedScreen extends StatelessWidget {
  const BookingConfirmedScreen({super.key, required this.appointment});
  final Appointment appointment;
  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final a = appointment;
    return PageFrame(
      bottom: BottomBar(child: Column(mainAxisSize: MainAxisSize.min, children: [
        AppButton(label: context.t('مواعيدي', 'My appointments'), onPressed: () {
          Navigator.of(context, rootNavigator: true).popUntil((r) => r.isFirst);
          context.read<TabCubit>().go(2);
        }),
        const SizedBox(height: T.s200),
        AppButton(kind: AppButtonKind.secondary, label: context.t('نسخ التفاصيل', 'Copy details'), icon: Icons.copy, onPressed: () async {
          await Fmt.copy('${a.ref} · ${a.service(ar)} · ${Fmt.dayLong(a.date, ar)} ${a.start}');
          if (context.mounted) toast(context, context.t('تم النسخ', 'Copied'));
        }),
      ])),
      child: ListView(padding: screenPad, children: [
        const SizedBox(height: T.s800),
        Center(child: Container(width: 80, height: 80, decoration: const BoxDecoration(color: T.forest700, shape: BoxShape.circle), child: const Icon(Icons.check, size: 40, color: Colors.white))),
        const SizedBox(height: T.s400),
        Text(context.t('تم تأكيد حجزك', 'Your booking is confirmed'), textAlign: TextAlign.center, style: AppText.titlePage(ar)),
        const SizedBox(height: T.s200),
        Center(child: Directionality(textDirection: TextDirection.ltr, child: Text(a.ref, style: AppText.value()))),
        const SizedBox(height: T.s200),
        const Center(child: DemoBadge()),
        const SizedBox(height: T.s500),
        ListGroup(children: [
          KvRow(context.t('مقدم الخدمة', 'Provider'), a.providerName),
          KvRow(context.t('الخدمة', 'Service'), a.service(ar)),
          KvRow(context.t('الموعد', 'When'), '${Fmt.dayLong(a.date, ar)} · ${a.start}'),
        ]),
      ]),
    );
  }
}

/// P-24 Handoff. No patient booking API exists yet (GAP-01), so nothing is
/// booked: the patient gets the details and is sent to the front desk.
class HandoffScreen extends StatelessWidget {
  const HandoffScreen({super.key, required this.draft});
  final BookingDraft draft;
  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final phone = draft.branch?.phone;
    return PageFrame(
      bottom: BottomBar(child: Column(mainAxisSize: MainAxisSize.min, children: [
        if (phone != null && phone.isNotEmpty) ...[
          AppButton(label: context.t('اتصل بالفرع', 'Call the branch'), icon: Icons.phone_outlined, onPressed: () => launchUrl(Uri.parse('tel:$phone'))),
          const SizedBox(height: T.s200),
        ],
        AppButton(kind: AppButtonKind.secondary, label: context.t('نسخ التفاصيل', 'Copy details'), icon: Icons.copy, onPressed: () async {
          await Fmt.copy('${draft.slot.providerName} · ${draft.service(ar)} · ${Fmt.dayLong(draft.slot.date, ar)} ${draft.slot.start}');
          if (context.mounted) toast(context, context.t('تم النسخ', 'Copied'));
        }),
      ])),
      child: Column(children: [
        const AppTopBar(),
        Expanded(child: ListView(padding: screenPad, children: [
          StatusBanner(kind: BannerKind.info, title: context.t('الحجز من التطبيق غير متاح بعد', 'Booking in the app is not available yet'), body: context.t('لم يتم حجز أي موعد. تواصل مع الفرع وأعطهم هذه التفاصيل.', 'Nothing has been booked. Contact the branch and give them these details.')),
          const SizedBox(height: T.s400),
          _summary(context, draft),
        ])),
      ]),
    );
  }
}
