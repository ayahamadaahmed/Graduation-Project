import 'package:equatable/equatable.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../core/network/api_exception.dart';
import '../../../core/util/fmt.dart';
import '../data/discovery_models.dart';
import '../data/discovery_repository.dart';

class SlotPickerState extends Equatable {
  const SlotPickerState({this.loading = true, this.error, this.demo = false, this.slots = const [], this.branchId, this.date, this.selected});
  final bool loading, demo;
  final ApiException? error;
  final List<Slot> slots;
  final String? branchId;
  final DateTime? date;
  final Slot? selected;

  List<(String, String, String)> get branches {
    final m = <String, (String, String, String)>{};
    for (final s in slots) {
      m[s.branchId] = (s.branchId, s.branchAr, s.branchEn);
    }
    return m.values.toList();
  }

  List<Slot> get inBranch => slots.where((s) => branchId == null || s.branchId == branchId).toList();
  Map<String, List<Slot>> get byDay {
    final m = <String, List<Slot>>{};
    for (final s in inBranch) {
      m.putIfAbsent(Fmt.iso(s.date), () => []).add(s);
    }
    for (final l in m.values) {
      l.sort((a, b) => a.start.compareTo(b.start));
    }
    return m;
  }

  List<Slot> get daySlots => byDay[date == null ? '' : Fmt.iso(date!)] ?? const [];

  SlotPickerState copyWith({bool? loading, ApiException? error, bool? demo, List<Slot>? slots, String? branchId, DateTime? date, Slot? selected, bool clearSelected = false}) =>
      SlotPickerState(loading: loading ?? this.loading, error: error, demo: demo ?? this.demo, slots: slots ?? this.slots, branchId: branchId ?? this.branchId, date: date ?? this.date, selected: clearSelected ? null : (selected ?? this.selected));

  @override
  List<Object?> get props => [loading, error?.code, slots.length, branchId, date, selected?.id];
}

/// P-20 slot picker. Slots come exactly as the API returns them (never
/// generated on the device).
class SlotPickerCubit extends Cubit<SlotPickerState> {
  SlotPickerCubit(this._repo, {this.doctorId, this.providerId, this.branchId}) : super(const SlotPickerState()) {
    load();
  }
  final DiscoveryRepository _repo;
  final String? doctorId, providerId, branchId;

  Future<void> load() async {
    emit(const SlotPickerState());
    try {
      final now = DateTime.now();
      final r = await _repo.availability(from: now, to: now.add(const Duration(days: 14)), doctorId: doctorId, providerId: providerId, branchId: branchId, orgType: doctorId == null ? 'laboratory' : null);
      final slots = r.data;
      final firstDay = slots.isEmpty ? null : (slots.map((e) => e.date).toList()..sort()).first;
      final b = slots.isEmpty ? null : slots.first.branchId;
      emit(SlotPickerState(loading: false, demo: r.demo, slots: slots, branchId: b, date: firstDay));
    } catch (e) {
      emit(SlotPickerState(loading: false, error: ApiException.from(e)));
    }
  }

  void pickBranch(String id) {
    final days = state.slots.where((s) => s.branchId == id).map((e) => e.date).toList()..sort();
    emit(state.copyWith(branchId: id, date: days.isEmpty ? null : days.first, clearSelected: true));
  }

  void pickDate(DateTime d) => emit(state.copyWith(date: d, clearSelected: true));
  void pick(Slot s) => emit(state.copyWith(selected: s));
}
