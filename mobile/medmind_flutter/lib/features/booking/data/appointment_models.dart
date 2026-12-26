import 'package:equatable/equatable.dart';

import '../../../core/util/fmt.dart';
import '../../discovery/data/discovery_models.dart';

enum ApptStatus { confirmed, pending, cancelled, completed }

/// What the patient picked before booking.
class BookingDraft extends Equatable {
  const BookingDraft({required this.slot, this.doctor, required this.serviceAr, required this.serviceEn, required this.price, required this.minutes, this.branch, this.prepAr = const [], this.prepEn = const []});
  final Slot slot;
  final Doctor? doctor;
  final String serviceAr, serviceEn;
  final int price, minutes;
  final Branch? branch;
  final List<String> prepAr, prepEn;

  bool get isLab => doctor == null;
  String service(bool ar) => ar ? serviceAr : serviceEn;

  @override
  List<Object?> get props => [slot.id, serviceEn];
}

class Appointment extends Equatable {
  const Appointment({
    required this.ref,
    required this.status,
    required this.date,
    required this.start,
    required this.minutes,
    required this.providerName,
    required this.branchAr,
    required this.branchEn,
    required this.serviceAr,
    required this.serviceEn,
    required this.price,
    this.doctorAr,
    this.doctorEn,
    this.addressAr,
    this.addressEn,
    this.phone,
    this.whatsapp,
    this.notes,
    this.history = const [],
    this.doctorId,
    this.providerId,
    this.branchId,
    this.cancelReason,
    this.online = false,
  });

  final String ref, start, providerName, branchAr, branchEn, serviceAr, serviceEn;
  final ApptStatus status;
  final DateTime date;
  final int minutes, price;
  final String? doctorAr, doctorEn, addressAr, addressEn, phone, whatsapp, notes, doctorId, providerId, branchId, cancelReason;

  /// An online consultation: it can open a video room.
  final bool online;

  /// (label ar, label en, when, via ar, via en)
  final List<(String, String, DateTime)> history;

  bool get isLab => doctorAr == null;
  String? doctor(bool ar) => ar ? doctorAr : doctorEn;
  String service(bool ar) => ar ? serviceAr : serviceEn;
  String branch(bool ar) => ar ? branchAr : branchEn;
  String? address(bool ar) => ar ? (addressAr ?? addressEn) : (addressEn ?? addressAr);

  bool get isUpcoming {
    final today = DateTime.now();
    final d0 = DateTime(today.year, today.month, today.day);
    return (status == ApptStatus.confirmed || status == ApptStatus.pending) && !date.isBefore(d0);
  }

  Appointment copyWith({ApptStatus? status, DateTime? date, String? start, String? cancelReason, List<(String, String, DateTime)>? history}) => Appointment(
        ref: ref, status: status ?? this.status, date: date ?? this.date, start: start ?? this.start, minutes: minutes,
        providerName: providerName, branchAr: branchAr, branchEn: branchEn, serviceAr: serviceAr, serviceEn: serviceEn, price: price,
        doctorAr: doctorAr, doctorEn: doctorEn, addressAr: addressAr, addressEn: addressEn, phone: phone, whatsapp: whatsapp,
        notes: notes, history: history ?? this.history, doctorId: doctorId, providerId: providerId, branchId: branchId,
        cancelReason: cancelReason ?? this.cancelReason, online: online,
      );

  /// Plain-text summary for copy / share.
  String summary(bool ar) {
    final l = <String>[
      '${ar ? 'رقم الحجز' : 'Booking'}: $ref',
      if (doctor(ar) != null) '${ar ? 'الطبيب' : 'Doctor'}: ${doctor(ar)}',
      '${ar ? 'الخدمة' : 'Service'}: ${service(ar)}',
      '${ar ? 'الموعد' : 'When'}: ${Fmt.dayLong(date, ar)} ${Fmt.hm(start)} (${ar ? 'القاهرة' : 'Cairo'})',
      '$providerName · ${branch(ar)}',
      if (address(ar) != null) address(ar)!,
    ];
    return l.join('\n');
  }

  @override
  List<Object?> get props => [ref, status, date, start];
}
