import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/config/app_config.dart';
import '../../../../core/l10n/l10n.dart';
import '../../../../core/state/load_cubit.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/util/fmt.dart';
import '../../../../core/widgets/app_button.dart';
import '../../../../core/widgets/focus_panel.dart';
import '../../../../core/widgets/kit.dart';
import '../../../auth/state/auth_bloc.dart';
import '../../../auth/state/auth_event.dart';
import '../../../booking/state/appointments_cubit.dart';
import '../../../booking/UI/screens/my_appointments_screen.dart';
import '../../../discovery/UI/screens/lab_tests_screen.dart';
import '../../../records/data/records_models.dart';
import '../../../records/data/records_repository.dart';
import '../../../records/UI/screens/records_screen.dart';
import '../../../shell/state/tab_cubit.dart';
import '../../../teleconsult/UI/screens/teleconsult_hub_screen.dart';
import '../../../account/UI/screens/account_pages.dart';

/// P-07 Home. Greeting, next appointment, latest result, quick actions.
/// When identity is not verified the records card is replaced by the
/// "restricted" card (no clinical data is requested at all).
class HomeScreen extends StatelessWidget {
  const HomeScreen({super.key});
  @override
  Widget build(BuildContext context) {
    final p = context.watch<AuthBloc>().state.patient;
    final verified = p?.identityState == 'identity_verified';
    return BlocProvider(
      create: (c) => LoadCubit<List<RecordItem>>(() => verified ? c.read<RecordsRepository>().timeline(limit: 3) : Future.value(const Result<List<RecordItem>>([]))),
      child: Builder(builder: (context) {
        final ar = context.isAr;
        final name = (ar ? (p?.displayName ?? p?.displayNameEn) : (p?.displayNameEn ?? p?.displayName)) ?? '';
        final first = name.split(' ').first;
        final tabs = context.read<TabCubit>();
        final appts = context.watch<AppointmentsCubit>();
        final next = appts.next;
        final recents = context.watch<LoadCubit<List<RecordItem>>>().state;
        final latest = recents.data?.where((r) => r.kind == RecordKind.lab || r.kind == RecordKind.imaging).toList();
        return PageFrame(
          child: RefreshIndicator(
            onRefresh: () async {
              context.read<AuthBloc>().add(const ProfileRefreshed());
              await context.read<LoadCubit<List<RecordItem>>>().load(silent: true);
            },
            child: ListView(padding: screenPad, children: [
              const SizedBox(height: T.s400),
              Row(children: [
                Avatar(Fmt.initials(name, ar)),
                const SizedBox(width: T.s300),
                Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(context.t('أهلاً', 'Hello'), style: AppText.bodyS(ar)),
                  Text(first, style: AppText.titlePage(ar)),
                ])),
                RoundIconButton(Icons.notifications_none, label: context.t('التنبيهات', 'Notifications'), onTap: () => pushIn(context, const NotificationsScreen())),
              ]),
              const SizedBox(height: T.s400),
              if (!verified)
                FocusPanel(padding: const EdgeInsets.all(T.s500), child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  const Icon(Icons.verified_user_outlined, color: T.terra300),
                  const SizedBox(height: T.s300),
                  Text(context.t('وثّق هويتك لفتح سجلاتك', 'Verify your identity to open your records'), style: AppText.titleSection(ar, T.textOnFocusPrimary)),
                  const SizedBox(height: T.s200),
                  Text(context.t('حتى ذلك الحين يمكنك البحث عن الأطباء والمستشفيات.', 'Until then you can still look for doctors and hospitals.'), style: AppText.bodyS(ar, T.textOnFocusSecondary)),
                  const SizedBox(height: T.s400),
                  AppButton(kind: AppButtonKind.accent, label: context.t('كيف أوثّق هويتي؟', 'How do I verify?'), onPressed: () => tabs.open(5, const IdentityScreen())),
                ]))
              else if (next != null) ...[
                Text(context.t('موعدك القادم', 'Your next appointment'), style: AppText.heading(ar)),
                const SizedBox(height: T.s200),
                AppointmentCard(a: next, onTap: () => tabs.open(2, AppointmentDetailScreen(ref: next.ref))),
              ] else
                AppCard(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(context.t('لا مواعيد قادمة', 'No upcoming appointments'), style: AppText.heading(ar)),
                  const SizedBox(height: T.s200),
                  Text(context.t('ابحث عن طبيب واحجز موعدك.', 'Find a doctor and book a visit.'), style: AppText.bodyS(ar)),
                  const SizedBox(height: T.s300),
                  AppButton(label: context.t('ابحث عن طبيب', 'Find a doctor'), onPressed: () => tabs.go(1)),
                ])),
              if (verified && next != null) ...[
                const SizedBox(height: T.s300),
              ],
              if (verified) ...[
                SectionTitle(context.t('أحدث نتيجة', 'Latest result'), action: context.t('الكل', 'All'), onAction: () => tabs.go(4)),
                if (recents.isLoading) const SkeletonList(count: 1)
                else if (latest == null || latest.isEmpty)
                  AppCard(child: Text(context.t('لا نتائج بعد. ستظهر هنا عندما يتيحها المعمل.', 'No results yet. They show here once the lab releases them.'), style: AppText.bodyS(ar)))
                else ListGroup(children: [for (final r in latest.take(2)) RecordRow(r: r)]),
                if (recents.demo) const Padding(padding: EdgeInsets.only(top: T.s200), child: DemoBadge()),
              ],
              SectionTitle(context.t('وصول سريع', 'Quick actions')),
              GridView.count(
                shrinkWrap: true, physics: const NeverScrollableScrollPhysics(), crossAxisCount: 2, mainAxisSpacing: T.s300, crossAxisSpacing: T.s300, childAspectRatio: 1.9,
                children: [
                  _Quick(Icons.person_search_outlined, context.t('ابحث عن طبيب', 'Find a doctor'), () => tabs.go(1)),
                  _Quick(Icons.science_outlined, context.t('احجز تحليل', 'Book a lab test'), () => tabs.open(1, const LabTestsScreen())),
                  _Quick(Icons.local_hospital_outlined, context.t('المستشفيات', 'Hospitals'), () => tabs.go(1)),
                  _Quick(Icons.folder_open_outlined, context.t('سجلاتي', 'My records'), () => tabs.go(4)),
                  if (AppConfig.useDemoData || next != null)
                    _Quick(Icons.video_call_outlined, context.t('زيارة مرئية', 'Video visit'), () => pushIn(context, const TeleconsultHubScreen())),
                ],
              ),
              const SizedBox(height: T.s800),
            ]),
          ),
        );
      }),
    );
  }
}

class _Quick extends StatelessWidget {
  const _Quick(this.icon, this.label, this.onTap);
  final IconData icon;
  final String label;
  final VoidCallback onTap;
  @override
  Widget build(BuildContext context) => AppCard(onTap: onTap, padding: const EdgeInsets.all(T.s300), child: Row(children: [
        IconTile(icon, size: 36),
        const SizedBox(width: T.s200),
        Expanded(child: Text(label, style: AppText.labelM(context.isAr))),
      ]));
}
