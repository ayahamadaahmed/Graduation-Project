import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../core/config/app_config.dart';
import '../../../core/network/api_exception.dart';
import '../data/appointment_models.dart';

/// Appointments for the signed-in patient.
///
/// There is NO patient appointment endpoint yet (GAP-01 booking, GAP-02 list).
/// With AppConfig.useDemoData the list lives in memory (seeded, and changed
/// by the booking / cancel / reschedule flows) so every screen can be used.
/// With demo off the list stays empty and the "R0" screens are shown.
class AppointmentsCubit extends Cubit<List<Appointment>> {
  AppointmentsCubit() : super(const []) {
    if (AppConfig.useDemoData) _seed();
  }

  bool get demo => AppConfig.useDemoData;
  static int _n = 418;

  void _seed() {
    final t = DateTime.now();
    final d0 = DateTime(t.year, t.month, t.day);
    emit([
      Appointment(
        ref: 'APT-2026-000418', status: ApptStatus.confirmed,
        date: d0.add(const Duration(days: 4)), start: '10:15', minutes: 15,
        providerName: 'Fictiva Specialist Hospital', branchAr: 'فرع النخيل', branchEn: 'Al-Nakheel branch',
        serviceAr: 'كشف', serviceEn: 'Consultation', price: 600,
        doctorAr: 'د. منى صالح', doctorEn: 'Dr. Mona Saleh', doctorId: 'demo-d-mona', online: true, providerId: 'demo-hospital', branchId: 'demo-b-nakheel',
        addressAr: '12 شارع فيكتيفا، النخيل، القاهرة', addressEn: '12 Fictiva St, Al-Nakheel, Cairo',
        phone: '+20 2 5550 0101', whatsapp: '+20 100 000 0101',
        history: [('تم الحجز', 'Booked', t.subtract(const Duration(days: 2)))],
      ),
      Appointment(
        ref: 'APT-2026-000433', status: ApptStatus.pending,
        date: d0.add(const Duration(days: 14)), start: '08:30', minutes: 15,
        providerName: 'Fictiva Lab', branchAr: 'فرع المعادي', branchEn: 'Maadi branch',
        serviceAr: 'صورة دهون الدم', serviceEn: 'Lipid panel', price: 350,
        providerId: 'demo-lab', branchId: 'demo-b-maadi',
        addressAr: '8 شارع 9، المعادي، القاهرة', addressEn: '8 Road 9, Maadi, Cairo', phone: '+20 2 5550 0201',
        history: [('تم الحجز', 'Booked', t.subtract(const Duration(hours: 5)))],
      ),
      Appointment(
        ref: 'APT-2026-000377', status: ApptStatus.completed,
        date: d0.subtract(const Duration(days: 18)), start: '11:00', minutes: 15,
        providerName: 'Fictiva Clinics', branchAr: 'فرع القاهرة', branchEn: 'Cairo branch',
        serviceAr: 'كشف', serviceEn: 'Consultation', price: 450,
        doctorAr: 'د. هشام نور', doctorEn: 'Dr. Hisham Nour', providerId: 'demo-clinic', branchId: 'demo-b-clinic-cairo',
        history: [('تم الحجز', 'Booked', d0.subtract(const Duration(days: 25)))],
      ),
    ]);
  }

  List<Appointment> get upcoming => (state.where((a) => a.isUpcoming).toList()..sort((a, b) => a.date.compareTo(b.date)));
  List<Appointment> get past => state.where((a) => a.status == ApptStatus.completed || (!a.isUpcoming && a.status != ApptStatus.cancelled)).toList();
  List<Appointment> get cancelled => state.where((a) => a.status == ApptStatus.cancelled).toList();
  Appointment? get next => upcoming.isEmpty ? null : upcoming.first;

  /// Demo only. Real booking needs the patient booking API (GAP-01).
  Appointment book(BookingDraft d, {String? notes}) {
    if (!demo) throw ApiException(code: 'BOOKING_NOT_AVAILABLE', message: 'Patient booking API not available');
    _n += 1;
    final b = d.branch;
    final a = Appointment(
      ref: 'APT-2026-${_n.toString().padLeft(6, '0')}',
      status: d.isLab ? ApptStatus.pending : ApptStatus.confirmed,
      date: d.slot.date, start: d.slot.start, minutes: d.minutes,
      providerName: d.slot.providerName, branchAr: d.slot.branchAr, branchEn: d.slot.branchEn,
      serviceAr: d.serviceAr, serviceEn: d.serviceEn, price: d.price,
      doctorAr: d.doctor?.nameAr, doctorEn: d.doctor?.nameEn, doctorId: d.doctor?.id,
      providerId: d.slot.providerId, branchId: d.slot.branchId,
      addressAr: b?.addressAr, addressEn: b?.addressEn, phone: b?.phone, whatsapp: b?.whatsapp,
      notes: notes, history: [('تم الحجز', 'Booked', DateTime.now())],
    );
    emit([...state, a]);
    return a;
  }

  void cancel(String ref, String reason) {
    emit([
      for (final a in state)
        a.ref == ref ? a.copyWith(status: ApptStatus.cancelled, cancelReason: reason, history: [...a.history, ('أُلغي', 'Cancelled', DateTime.now())]) : a
    ]);
  }

  void reschedule(String ref, DateTime date, String start) {
    emit([
      for (final a in state)
        a.ref == ref ? a.copyWith(date: date, start: start, history: [...a.history, ('تم تغيير الموعد', 'Rescheduled', DateTime.now())]) : a
    ]);
  }

  Appointment? byRef(String ref) {
    for (final a in state) {
      if (a.ref == ref) return a;
    }
    return null;
  }
}
