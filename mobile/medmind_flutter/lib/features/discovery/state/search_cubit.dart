import 'package:equatable/equatable.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../core/network/api_exception.dart';
import '../../../core/state/load_cubit.dart';
import '../../../core/util/fmt.dart';
import '../data/discovery_models.dart';
import '../data/discovery_repository.dart';

class SearchState extends Equatable {
  const SearchState({
    this.query = '',
    this.tab = 0,
    this.filters = const SearchFilters(),
    this.doctors = const Load(),
    this.places = const Load(),
    this.slots = const Load(),
  });
  final String query;

  /// 0 doctors, 1 places, 2 appointment times
  final int tab;
  final SearchFilters filters;
  final Load<List<Doctor>> doctors;
  final Load<List<Provider>> places;
  final Load<List<Slot>> slots;

  SearchState copyWith({String? query, int? tab, SearchFilters? filters, Load<List<Doctor>>? doctors, Load<List<Provider>>? places, Load<List<Slot>>? slots}) =>
      SearchState(query: query ?? this.query, tab: tab ?? this.tab, filters: filters ?? this.filters, doctors: doctors ?? this.doctors, places: places ?? this.places, slots: slots ?? this.slots);

  @override
  List<Object?> get props => [query, tab, filters.activeCount, filters.orgType, filters.governorate, filters.dateFrom, filters.part, filters.acceptingOnly, doctors, places, slots];
}

/// Drives P-08 / P-09 / P-10. Real endpoints: /search/doctors,
/// /search/providers, /search/availability.
class SearchCubit extends Cubit<SearchState> {
  SearchCubit(this._repo) : super(const SearchState());
  final DiscoveryRepository _repo;

  /// Starts a search. [tab]: 0 doctors, 1 places, 2 times.
  Future<void> start({String query = '', int tab = 0, SearchFilters filters = const SearchFilters()}) {
    emit(SearchState(query: query, tab: tab, filters: filters));
    return _run();
  }

  void setTab(int t) => emit(state.copyWith(tab: t));
  Future<void> setQuery(String q) {
    emit(state.copyWith(query: q));
    return _run();
  }

  Future<void> setFilters(SearchFilters f) {
    emit(state.copyWith(filters: f));
    return _run();
  }

  Future<void> retry() => _run();

  Future<void> _run() async {
    final q = state.query.trim();
    final f = state.filters;
    emit(state.copyWith(doctors: const Load(), places: const Load(), slots: const Load()));
    final from = f.dateFrom ?? DateTime.now();
    String? tf, tt;
    if (f.part != null) {
      tf = ['08:00', '12:00', '17:00'][f.part!];
      tt = ['12:00', '17:00', '23:59'][f.part!];
    }
    await Future.wait([
      _guard<List<Doctor>>(() => _repo.searchDoctors(q: q, orgType: f.orgType, governorate: f.governorate), (l) => emit(state.copyWith(doctors: l)), post: (d) => f.acceptingOnly ? d.where((x) => x.accepting).toList() : d),
      _guard<List<Provider>>(() => _repo.searchProviders(q: q, orgType: f.orgType, governorate: f.governorate), (l) => emit(state.copyWith(places: l))),
      _guard<List<Slot>>(() => _repo.availability(from: from, to: f.dateTo ?? from.add(const Duration(days: 14)), timeFrom: tf, timeTo: tt, orgType: f.orgType, governorate: f.governorate), (l) => emit(state.copyWith(slots: l)),
          post: (s) => q.isEmpty ? s : s.where((x) => '${x.doctorAr ?? ''} ${x.doctorEn ?? ''} ${x.specialtyAr ?? ''} ${x.specialtyEn ?? ''} ${x.providerName} ${x.branchAr} ${x.branchEn}'.toLowerCase().contains(q.toLowerCase())).toList()),
    ]);
  }

  Future<void> _guard<D>(Future<Result<D>> Function() f, void Function(Load<D>) set, {D Function(D)? post}) async {
    try {
      final r = await f();
      set(Load(status: LoadStatus.ready, data: post == null ? r.data : post(r.data), demo: r.demo));
    } catch (e) {
      set(Load(status: LoadStatus.error, error: ApiException.from(e)));
    }
  }


  /// Earliest slot per doctor from the current slot list (display only).
  Map<String, Slot> nextByDoctor() {
    final m = <String, Slot>{};
    for (final s in state.slots.data ?? const <Slot>[]) {
      final id = s.doctorId;
      if (id == null) continue;
      final cur = m[id];
      if (cur == null || '${Fmt.iso(s.date)}${s.start}'.compareTo('${Fmt.iso(cur.date)}${cur.start}') < 0) m[id] = s;
    }
    return m;
  }
}
