import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/util/fmt.dart';
import '../../../../core/widgets/app_button.dart';
import '../../../../core/widgets/kit.dart';
import '../../data/discovery_models.dart';
import '../../state/search_cubit.dart';
import '../widgets/cards.dart';
import 'doctor_profile_screen.dart';
import 'provider_profile_screen.dart';

/// P-09 Search results (+ empty state) and P-10 filters sheet.
class SearchResultsScreen extends StatefulWidget {
  const SearchResultsScreen({super.key});
  @override
  State<SearchResultsScreen> createState() => _SearchResultsScreenState();
}

class _SearchResultsScreenState extends State<SearchResultsScreen> {
  final _c = TextEditingController();

  @override
  void initState() {
    super.initState();
    _c.text = context.read<SearchCubit>().state.query;
  }

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  Future<void> _filters() async {
    final cubit = context.read<SearchCubit>();
    final f = await showAppSheet<SearchFilters>(context, title: context.t('تصفية', 'Filters'), builder: (c) => FiltersSheet(initial: cubit.state.filters, count: cubit.state.tab == 0 ? cubit.state.doctors.data?.length : null));
    if (f != null) cubit.setFilters(f);
  }

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return BlocBuilder<SearchCubit, SearchState>(builder: (context, s) {
      final cubit = context.read<SearchCubit>();
      final next = cubit.nextByDoctor();
      return PageFrame(
        child: Column(children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(T.s500, T.s300, T.s500, T.s200),
            child: Row(children: [
              const RoundBackButtonSlot(),
              const SizedBox(width: T.s300),
              Expanded(child: SearchField(controller: _c, hint: context.t('ابحث', 'Search'), onSubmitted: cubit.setQuery)),
              const SizedBox(width: T.s200),
              RoundIconButton(Icons.tune, label: context.t('تصفية', 'Filters'), dot: s.filters.activeCount > 0, onTap: _filters),
            ]),
          ),
          Padding(
            padding: const EdgeInsets.fromLTRB(T.s500, T.s100, T.s500, T.s300),
            child: SegmentTabs(labels: [context.t('الأطباء', 'Doctors'), context.t('الأماكن', 'Places'), context.t('المواعيد', 'Times')], index: s.tab, onChanged: cubit.setTab),
          ),
          Expanded(
            child: ListView(padding: screenPad, children: [
              if (s.tab == 0) _doctors(context, s, next, cubit, ar),
              if (s.tab == 1) _places(context, s, cubit),
              if (s.tab == 2) _slots(context, s, cubit),
            ]),
          ),
        ]),
      );
    });
  }

  Widget _empty(BuildContext context, SearchCubit cubit, SearchState s) => EmptyState(
        icon: Icons.calendar_today_outlined,
        title: context.t('لا نتائج مطابقة', 'No matching results'),
        body: context.t('جرّب فرعًا آخر أو محافظة أقرب، أو ابحث بالتخصص بدل اسم الطبيب.', 'Try another branch or a nearer governorate, or search by specialty instead of doctor name.'),
        actions: [
          if (s.filters.governorate != null) Pill(context.t('كل المحافظات', 'All governorates'), onTap: () => cubit.setFilters(s.filters.copyWith(clearGov: true))),
          if (s.filters.activeCount > 0) Pill(context.t('إعادة الضبط', 'Reset filters'), onTap: () => cubit.setFilters(const SearchFilters())),
        ],
      );

  Widget _doctors(BuildContext context, SearchState s, Map<String, Slot> next, SearchCubit cubit, bool ar) => LoadView<List<Doctor>>(
        load: s.doctors, onRetry: cubit.retry,
        builder: (c, list) => list.isEmpty
            ? _empty(c, cubit, s)
            : Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                Padding(padding: const EdgeInsets.only(bottom: T.s300), child: Text(c.t('${list.length} طبيب', '${list.length} doctors'), style: AppText.bodyS(ar))),
                for (final d in list) DoctorCard(doctor: d, next: next[d.id], onTap: () => pushIn(c, DoctorProfileScreen(doctor: d))),
              ]),
      );

  Widget _places(BuildContext context, SearchState s, SearchCubit cubit) => LoadView<List<Provider>>(
        load: s.places, onRetry: cubit.retry,
        builder: (c, list) => list.isEmpty ? _empty(c, cubit, s) : Column(children: [for (final p in list) PlaceCard(provider: p, onTap: () => pushIn(c, ProviderProfileScreen(provider: p)))]),
      );

  Widget _slots(BuildContext context, SearchState s, SearchCubit cubit) => LoadView<List<Slot>>(
        load: s.slots, onRetry: cubit.retry,
        builder: (c, list) {
          if (list.isEmpty) return _empty(c, cubit, s);
          final sorted = [...list]..sort((a, b) => '${Fmt.iso(a.date)}${a.start}'.compareTo('${Fmt.iso(b.date)}${b.start}'));
          return Column(children: [
            for (final sl in sorted.take(40))
              SlotCard(slot: sl, onTap: () {
                if (sl.doctorId != null) {
                  final d = s.doctors.data?.where((x) => x.id == sl.doctorId).firstOrNull;
                  if (d != null) {
                    pushIn(c, DoctorProfileScreen(doctor: d));
                    return;
                  }
                }
                pushIn(c, ProviderProfileScreen(provider: Provider(id: sl.providerId, name: sl.providerName, slug: '', orgType: sl.orgType)));
              }),
          ]);
        },
      );
}

/// Back button that works inside a Row without extra props.
class RoundBackButtonSlot extends StatelessWidget {
  const RoundBackButtonSlot({super.key});
  @override
  Widget build(BuildContext context) => RoundIconButton(
        Directionality.of(context) == TextDirection.rtl ? Icons.chevron_right : Icons.chevron_left,
        label: context.t('رجوع', 'Back'),
        onTap: () => Navigator.of(context).maybePop(),
      );
}

class FiltersSheet extends StatefulWidget {
  const FiltersSheet({super.key, required this.initial, this.count});
  final SearchFilters initial;
  final int? count;
  @override
  State<FiltersSheet> createState() => _FiltersSheetState();
}

class _FiltersSheetState extends State<FiltersSheet> {
  late SearchFilters f = widget.initial;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final govs = const [('Cairo', 'القاهرة', 'Cairo'), ('Giza', 'الجيزة', 'Giza'), ('Alexandria', 'الإسكندرية', 'Alexandria')];
    Widget label(String t) => Padding(padding: const EdgeInsets.only(top: T.s400, bottom: T.s200), child: Text(t, style: AppText.labelM(ar)));
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      label(context.t('نوع مقدم الخدمة', 'Provider type')),
      Wrap(spacing: T.s200, runSpacing: T.s200, children: [
        Pill(context.t('الكل', 'All'), selected: f.orgType == null, onTap: () => setState(() => f = f.copyWith(clearOrg: true))),
        for (final o in const ['clinic', 'hospital', 'laboratory']) Pill(orgLabel(context, o), selected: f.orgType == o, onTap: () => setState(() => f = f.copyWith(orgType: o))),
      ]),
      label(context.t('المحافظة', 'Governorate')),
      DropdownButtonFormField<String?>(
        initialValue: f.governorate,
        decoration: InputDecoration(border: OutlineInputBorder(borderRadius: BorderRadius.circular(T.rL)), filled: true, fillColor: T.surface),
        items: [DropdownMenuItem<String?>(value: null, child: Text(context.t('كل المحافظات', 'All governorates'))), for (final g in govs) DropdownMenuItem<String?>(value: g.$1, child: Text(ar ? g.$2 : g.$3))],
        onChanged: (v) => setState(() => f = v == null ? f.copyWith(clearGov: true) : f.copyWith(governorate: v)),
      ),
      label(context.t('التاريخ', 'Date')),
      OutlinedButton.icon(
        style: OutlinedButton.styleFrom(minimumSize: const Size.fromHeight(52), shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(T.rL)), side: const BorderSide(color: T.borderInput), foregroundColor: T.textPrimary),
        icon: const Icon(Icons.calendar_today_outlined, size: 18),
        label: Text(f.dateFrom == null ? context.t('أي تاريخ (14 يومًا)', 'Any date (14 days)') : '${Fmt.dayLong(f.dateFrom!, ar)} – ${Fmt.dayLong(f.dateTo ?? f.dateFrom!, ar)}'),
        onPressed: () async {
          final now = DateTime.now();
          final r = await showDateRangePicker(context: context, firstDate: now, lastDate: now.add(const Duration(days: 90)));
          if (r != null) setState(() => f = f.copyWith(dateFrom: r.start, dateTo: r.end));
        },
      ),
      label(context.t('وقت اليوم', 'Time of day')),
      Wrap(spacing: T.s200, children: [
        for (final p in [(0, context.t('صباحًا', 'Morning')), (1, context.t('ظهرًا', 'Afternoon')), (2, context.t('مساءً', 'Evening'))])
          Pill(p.$2, selected: f.part == p.$1, onTap: () => setState(() => f = f.part == p.$1 ? f.copyWith(clearPart: true) : f.copyWith(part: p.$1))),
      ]),
      const SizedBox(height: T.s300),
      Row(children: [
        Expanded(child: Text(context.t('يقبل مرضى جددًا فقط', 'Accepting new patients only'), style: AppText.bodyM(ar))),
        AppSwitch(value: f.acceptingOnly, onChanged: (v) => setState(() => f = f.copyWith(acceptingOnly: v))),
      ]),
      const SizedBox(height: T.s400),
      Row(children: [
        Expanded(child: AppButton(kind: AppButtonKind.secondary, label: context.t('إعادة الضبط', 'Reset'), onPressed: () => setState(() => f = const SearchFilters()))),
        const SizedBox(width: T.s300),
        Expanded(child: AppButton(label: context.t('عرض النتائج', 'Show results'), onPressed: () => Navigator.pop(context, f))),
      ]),
    ]);
  }
}
