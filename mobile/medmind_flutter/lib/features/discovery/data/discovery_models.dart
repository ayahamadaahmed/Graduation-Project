import '../../../core/util/fmt.dart';

String _s(Object? v) => v?.toString() ?? '';

class Doctor {
  const Doctor({
    required this.id,
    required this.providerId,
    required this.providerName,
    required this.orgType,
    required this.specialtyCode,
    required this.specialtyAr,
    required this.specialtyEn,
    required this.nameAr,
    required this.nameEn,
    this.fee,
    this.years,
    this.accepting = true,
    this.rating,
  });

  factory Doctor.fromJson(Map<String, dynamic> j) => Doctor(
        id: _s(j['id']),
        providerId: _s(j['provider_id']),
        providerName: _s(j['provider_name']),
        orgType: _s(j['provider_org_type']),
        specialtyCode: _s(j['specialty_code']),
        specialtyAr: _s(j['specialty_name_ar']),
        specialtyEn: _s(j['specialty_name_en']),
        nameAr: _s(j['full_name_ar']),
        nameEn: _s(j['full_name_en']),
        fee: j['consultation_fee']?.toString(),
        years: (j['experience_years'] as num?)?.toInt(),
        accepting: j['accepting_new_patients'] as bool? ?? true,
        rating: j['rating_avg']?.toString(),
      );

  final String id, providerId, providerName, orgType, specialtyCode, specialtyAr, specialtyEn, nameAr, nameEn;
  final String? fee, rating;
  final int? years;
  final bool accepting;

  String name(bool ar) {
    final n = ar ? (nameAr.isNotEmpty ? nameAr : nameEn) : (nameEn.isNotEmpty ? nameEn : nameAr);
    return n;
  }

  String specialty(bool ar) => ar ? (specialtyAr.isNotEmpty ? specialtyAr : specialtyEn) : (specialtyEn.isNotEmpty ? specialtyEn : specialtyAr);
  String get initialsAr => Fmt.initials(nameAr.isNotEmpty ? nameAr : nameEn, true);
  String initials(bool ar) => Fmt.initials(name(ar), ar);
}

class Slot {
  const Slot({
    required this.id,
    required this.providerId,
    required this.providerName,
    required this.branchId,
    required this.branchAr,
    required this.branchEn,
    required this.date,
    required this.start,
    required this.end,
    this.doctorId,
    this.doctorAr,
    this.doctorEn,
    this.specialtyAr,
    this.specialtyEn,
    this.orgType = '',
    this.governorate,
  });

  factory Slot.fromJson(Map<String, dynamic> j) => Slot(
        id: _s(j['id']),
        providerId: _s(j['provider_id']),
        providerName: _s(j['provider_name']),
        orgType: _s(j['provider_org_type']),
        branchId: _s(j['branch_id']),
        branchAr: _s(j['branch_name_ar']),
        branchEn: _s(j['branch_name_en']),
        governorate: j['governorate'] as String?,
        doctorId: j['doctor_id']?.toString(),
        doctorAr: j['doctor_name_ar'] as String?,
        doctorEn: j['doctor_name_en'] as String?,
        specialtyAr: j['specialty_name_ar'] as String?,
        specialtyEn: j['specialty_name_en'] as String?,
        date: Fmt.date(_s(j['slot_date'])) ?? DateTime.now(),
        start: Fmt.hm(_s(j['start_time'])),
        end: Fmt.hm(_s(j['end_time'])),
      );

  final String id, providerId, providerName, orgType, branchId, branchAr, branchEn, start, end;
  final String? doctorId, doctorAr, doctorEn, specialtyAr, specialtyEn, governorate;
  final DateTime date;

  String branch(bool ar) => ar ? (branchAr.isNotEmpty ? branchAr : branchEn) : (branchEn.isNotEmpty ? branchEn : branchAr);
  String? doctor(bool ar) => ar ? (doctorAr ?? doctorEn) : (doctorEn ?? doctorAr);

  /// Minutes between start and end, for display only.
  int get minutes {
    int m(String t) {
      final p = t.split(':');
      return int.parse(p[0]) * 60 + int.parse(p[1]);
    }
    try {
      return m(end) - m(start);
    } catch (_) {
      return 0;
    }
  }

  /// 0 morning (<12), 1 afternoon (<17), 2 evening. Grouping only; slots
  /// themselves are never generated or altered.
  int get part {
    final h = int.tryParse(start.split(':').first) ?? 0;
    return h < 12 ? 0 : (h < 17 ? 1 : 2);
  }
}

class Provider {
  const Provider({required this.id, required this.name, required this.slug, required this.orgType});
  factory Provider.fromJson(Map<String, dynamic> j) => Provider(id: _s(j['id']), name: _s(j['name']), slug: _s(j['slug']), orgType: _s(j['org_type'] ?? j['provider_org_type']));
  final String id, name, slug, orgType;
}

class Branch {
  const Branch({
    required this.id,
    required this.providerId,
    required this.code,
    required this.nameAr,
    required this.nameEn,
    this.addressAr,
    this.addressEn,
    this.governorate,
    this.phone,
    this.whatsapp,
    this.hours = const [],
  });
  factory Branch.fromJson(Map<String, dynamic> j) => Branch(
        id: _s(j['id']),
        providerId: _s(j['provider_id']),
        code: _s(j['code']),
        nameAr: _s(j['name_ar']),
        nameEn: _s(j['name_en']),
        addressAr: j['address_ar'] as String?,
        addressEn: j['address_en'] as String?,
        governorate: j['governorate'] as String?,
        phone: j['phone'] as String?,
        whatsapp: j['whatsapp'] as String?,
      );
  final String id, providerId, code, nameAr, nameEn;
  final String? addressAr, addressEn, governorate, phone, whatsapp;

  /// (label ar, label en, hours or null = closed). Only demo branches carry
  /// hours: the public API does not expose them yet.
  final List<(String, String, String?)> hours;

  String name(bool ar) => ar ? (nameAr.isNotEmpty ? nameAr : nameEn) : (nameEn.isNotEmpty ? nameEn : nameAr);
  String? address(bool ar) => ar ? (addressAr ?? addressEn) : (addressEn ?? addressAr);
}

class Specialty {
  const Specialty(this.code, this.nameAr, this.nameEn, this.doctors, {this.icon = 'heart'});
  final String code, nameAr, nameEn, icon;
  final int doctors;
  String name(bool ar) => ar ? nameAr : nameEn;
}

class Department {
  const Department(this.id, this.nameAr, this.nameEn, this.descAr, this.descEn, this.specialties, {this.branchOnly});
  final String id, nameAr, nameEn, descAr, descEn;
  final List<Specialty> specialties;

  /// Name of the only branch that has this department, when not all.
  final String? branchOnly;
  String name(bool ar) => ar ? nameAr : nameEn;
  String desc(bool ar) => ar ? descAr : descEn;
}

class ServiceItem {
  const ServiceItem(this.nameAr, this.nameEn, this.price, this.minutes);
  final String nameAr, nameEn;
  final int price, minutes;
  String name(bool ar) => ar ? nameAr : nameEn;
}

class LabTest {
  const LabTest({required this.id, required this.nameAr, required this.nameEn, required this.price, required this.minutes, this.prepAr = const [], this.prepEn = const []});
  final String id, nameAr, nameEn;
  final int price, minutes;
  final List<String> prepAr, prepEn;
  bool get needsPrep => prepAr.isNotEmpty;
  String name(bool ar) => ar ? nameAr : nameEn;
  List<String> prep(bool ar) => ar ? prepAr : prepEn;
}

class SearchFilters {
  const SearchFilters({this.orgType, this.governorate, this.dateFrom, this.dateTo, this.part, this.acceptingOnly = false});
  final String? orgType, governorate;
  final DateTime? dateFrom, dateTo;

  /// 0 morning, 1 noon, 2 evening
  final int? part;
  final bool acceptingOnly;

  int get activeCount => [orgType, governorate, dateFrom, part].where((e) => e != null).length + (acceptingOnly ? 1 : 0);

  SearchFilters copyWith({String? orgType, bool clearOrg = false, String? governorate, bool clearGov = false, DateTime? dateFrom, DateTime? dateTo, bool clearDates = false, int? part, bool clearPart = false, bool? acceptingOnly}) => SearchFilters(
        orgType: clearOrg ? null : (orgType ?? this.orgType),
        governorate: clearGov ? null : (governorate ?? this.governorate),
        dateFrom: clearDates ? null : (dateFrom ?? this.dateFrom),
        dateTo: clearDates ? null : (dateTo ?? this.dateTo),
        part: clearPart ? null : (part ?? this.part),
        acceptingOnly: acceptingOnly ?? this.acceptingOnly,
      );
}
