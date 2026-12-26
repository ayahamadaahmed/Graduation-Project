import '../../../core/util/fmt.dart';

String _s(Object? v) => v?.toString() ?? '';

class ContactItem {
  const ContactItem({required this.id, required this.type, required this.masked, required this.verified, required this.preferred});
  factory ContactItem.fromJson(Map<String, dynamic> j) => ContactItem(id: _s(j['id']), type: _s(j['contact_type']), masked: _s(j['value_masked']), verified: j['is_verified'] == true, preferred: j['is_preferred'] == true);
  final String id, type, masked;
  final bool verified, preferred;
  bool get isPhone => type.toLowerCase().contains('phone') || type.toLowerCase().contains('mobile');
}

class PrefItem {
  const PrefItem({required this.channel, required this.optIn, required this.locale});
  factory PrefItem.fromJson(Map<String, dynamic> j) => PrefItem(channel: _s(j['channel']), optIn: j['opt_in'] == true, locale: _s(j['locale']));
  final String channel, locale;
  final bool optIn;
  PrefItem copyWith({bool? optIn, String? locale}) => PrefItem(channel: channel, optIn: optIn ?? this.optIn, locale: locale ?? this.locale);
}

class EmergencyContact {
  const EmergencyContact({required this.id, required this.name, required this.relationship, required this.phoneMasked});
  factory EmergencyContact.fromJson(Map<String, dynamic> j) => EmergencyContact(id: _s(j['id']), name: _s(j['full_name']), relationship: j['relationship'] as String?, phoneMasked: _s(j['phone_masked']));
  final String id, name, phoneMasked;
  final String? relationship;
}

class ConsentItem {
  const ConsentItem({required this.id, required this.providerId, required this.type, required this.status, this.validTo});
  factory ConsentItem.fromJson(Map<String, dynamic> j) => ConsentItem(id: _s(j['id']), providerId: _s(j['provider_id']), type: _s(j['consent_type']), status: _s(j['status']), validTo: Fmt.dateTime(_s(j['valid_to'])));
  final String id, providerId, type, status;
  final DateTime? validTo;
  bool get granted => status == 'granted';
}

class GrantItem {
  const GrantItem({required this.id, required this.ownerProviderId, required this.granteeProviderId, required this.scope, required this.purpose, this.expiresAt, this.revokedAt});
  factory GrantItem.fromJson(Map<String, dynamic> j) => GrantItem(
        id: _s(j['id']), ownerProviderId: _s(j['owner_provider_id']), granteeProviderId: _s(j['grantee_provider_id']),
        scope: _s(j['scope']), purpose: _s(j['purpose']), expiresAt: Fmt.dateTime(_s(j['expires_at'])), revokedAt: Fmt.dateTime(_s(j['revoked_at'])),
      );
  final String id, ownerProviderId, granteeProviderId, scope, purpose;
  final DateTime? expiresAt, revokedAt;
  bool get active => revokedAt == null && (expiresAt == null || expiresAt!.isAfter(DateTime.now()));
}

class DataRequest {
  const DataRequest({required this.id, required this.type, required this.status, required this.createdAt, this.dueBy, this.note});
  factory DataRequest.fromJson(Map<String, dynamic> j) => DataRequest(id: _s(j['id']), type: _s(j['request_type']), status: _s(j['status']), createdAt: Fmt.dateTime(_s(j['created_at'])), dueBy: Fmt.date(_s(j['due_by'])), note: j['resolution_note'] as String?);
  final String id, type, status;
  final DateTime? createdAt, dueBy;
  final String? note;
}
