import 'package:equatable/equatable.dart';

/// Whether the patient agreed to the consultation being recorded.
enum ConsentStatus {
  pending,
  accepted,
  declined;

  static ConsentStatus fromWire(Object? v) {
    switch (v?.toString()) {
      case 'accepted':
        return ConsentStatus.accepted;
      case 'declined':
        return ConsentStatus.declined;
      default:
        return ConsentStatus.pending;
    }
  }

  String get wire => name;
}

/// What our backend returns for a room: where to connect and a short-lived
/// token. The app never mints a token itself and never holds a LiveKit secret.
class TeleconsultAccess extends Equatable {
  const TeleconsultAccess({
    required this.livekitUrl,
    required this.roomName,
    required this.token,
    required this.role,
    required this.identity,
    this.expiresAt,
  });

  final String livekitUrl;
  final String roomName;
  final String token;
  final String role;
  final String identity;
  final DateTime? expiresAt;

  bool get isUsable => livekitUrl.isNotEmpty && token.isNotEmpty;

  TeleconsultAccess withUrl(String url) => TeleconsultAccess(
        livekitUrl: url,
        roomName: roomName,
        token: token,
        role: role,
        identity: identity,
        expiresAt: expiresAt,
      );

  factory TeleconsultAccess.fromJson(Map<String, dynamic> j) => TeleconsultAccess(
        livekitUrl: (j['livekit_url'] ?? j['url'] ?? '').toString(),
        roomName: (j['room_name'] ?? j['room'] ?? '').toString(),
        token: (j['token'] ?? '').toString(),
        role: (j['role'] ?? 'patient').toString(),
        identity: (j['identity'] ?? '').toString(),
        expiresAt: DateTime.tryParse((j['expires_at'] ?? '').toString()),
      );

  @override
  List<Object?> get props => [livekitUrl, roomName, token, role, identity];
}

/// One online visit as the hub lists it.
class TeleconsultVisit extends Equatable {
  const TeleconsultVisit({
    required this.appointmentId,
    required this.counterpart,
    required this.date,
    required this.start,
    required this.branchAr,
    required this.branchEn,
    this.reasonAr = '',
    this.reasonEn = '',
    this.confirmed = true,
    this.past = false,
    this.consent = ConsentStatus.pending,
    this.ended = false,
  });

  final String appointmentId;
  final String counterpart;
  final DateTime date;
  final String start;
  final String branchAr;
  final String branchEn;
  final String reasonAr;
  final String reasonEn;
  final bool confirmed;
  final bool past;
  final ConsentStatus consent;
  final bool ended;

  String branch(bool ar) => ar ? branchAr : branchEn;
  String reason(bool ar) => ar ? reasonAr : reasonEn;

  factory TeleconsultVisit.fromJson(Map<String, dynamic> j) => TeleconsultVisit(
        appointmentId: (j['appointment_id'] ?? j['id'] ?? '').toString(),
        counterpart: (j['counterpart_name'] ?? j['counterpart'] ?? '').toString(),
        date: DateTime.tryParse((j['date'] ?? '').toString()) ?? DateTime.now(),
        start: (j['start'] ?? j['start_time'] ?? '--:--').toString(),
        branchAr: (j['branch_ar'] ?? j['branch'] ?? '').toString(),
        branchEn: (j['branch_en'] ?? j['branch'] ?? '').toString(),
        reasonAr: (j['reason_ar'] ?? '').toString(),
        reasonEn: (j['reason_en'] ?? '').toString(),
        confirmed: j['confirmed'] != false,
        past: j['past'] == true,
        consent: ConsentStatus.fromWire(j['consent']),
        ended: j['ended'] == true,
      );

  @override
  List<Object?> get props => [appointmentId, counterpart, date, start, confirmed, past, consent, ended];
}
