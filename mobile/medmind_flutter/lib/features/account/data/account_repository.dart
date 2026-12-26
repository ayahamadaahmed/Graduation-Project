import '../../../core/network/api_client.dart';
import 'account_models.dart';

/// All REAL: /patients/me/{contacts,notification-preferences,
/// emergency-contacts,consents,access-grants,data-requests}.
class AccountRepository {
  AccountRepository(this._api);
  final ApiClient _api;
  static const _p = '/api/v1/patients/me';

  List<Map<String, dynamic>> _l(Object? d) => (d as List).map((e) => Map<String, dynamic>.from(e as Map)).toList();

  Future<List<ContactItem>> contacts() async => _l((await _api.dio.get('$_p/contacts')).data).map(ContactItem.fromJson).toList();
  Future<ContactItem> addEmail(String email) async => ContactItem.fromJson(Map<String, dynamic>.from((await _api.dio.post('$_p/contacts', data: {'email': email})).data as Map));
  Future<ContactItem> verifyContact(String id, String code) async => ContactItem.fromJson(Map<String, dynamic>.from((await _api.dio.post('$_p/contacts/$id/verify', data: {'code': code})).data as Map));

  Future<List<PrefItem>> prefs() async => _l((await _api.dio.get('$_p/notification-preferences')).data).map(PrefItem.fromJson).toList();
  Future<List<PrefItem>> setPref(PrefItem p) async => _l((await _api.dio.patch('$_p/notification-preferences', data: {
        'preferences': [{'channel': p.channel, 'opt_in': p.optIn, 'locale': p.locale}]
      })).data).map(PrefItem.fromJson).toList();

  Future<List<EmergencyContact>> emergency() async => _l((await _api.dio.get('$_p/emergency-contacts')).data).map(EmergencyContact.fromJson).toList();
  Future<EmergencyContact> addEmergency({required String name, String? relationship, required String phone}) async => EmergencyContact.fromJson(Map<String, dynamic>.from((await _api.dio.post('$_p/emergency-contacts', data: {'full_name': name, 'relationship': relationship, 'phone': phone})).data as Map));
  Future<void> removeEmergency(String id) async => _api.dio.delete('$_p/emergency-contacts/$id');

  Future<List<ConsentItem>> consents() async => _l((await _api.dio.get('$_p/consents')).data).map(ConsentItem.fromJson).toList();
  Future<ConsentItem> setConsent({required String providerId, required String type, required bool granted}) async => ConsentItem.fromJson(Map<String, dynamic>.from((await _api.dio.put('$_p/consents', data: {'provider_id': providerId, 'consent_type': type, 'status': granted ? 'granted' : 'revoked'})).data as Map));

  Future<List<GrantItem>> grants() async => _l((await _api.dio.get('$_p/access-grants')).data).map(GrantItem.fromJson).toList();
  Future<GrantItem> createGrant({required String ownerProviderId, required String granteeProviderId, required String scope, String purpose = 'patient_request', DateTime? expiresAt}) async => GrantItem.fromJson(Map<String, dynamic>.from((await _api.dio.post('$_p/access-grants', data: {
        'owner_provider_id': ownerProviderId, 'grantee_provider_id': granteeProviderId, 'scope': scope, 'purpose': purpose,
        if (expiresAt != null) 'expires_at': expiresAt.toUtc().toIso8601String(),
      })).data as Map));
  Future<void> revokeGrant(String id) async => _api.dio.delete('$_p/access-grants/$id');

  Future<List<DataRequest>> dataRequests() async => _l((await _api.dio.get('$_p/data-requests')).data).map(DataRequest.fromJson).toList();
  Future<DataRequest> createDataRequest(String type, {String? details}) async => DataRequest.fromJson(Map<String, dynamic>.from((await _api.dio.post('$_p/data-requests', data: {'request_type': type, if (details != null) 'details': details})).data as Map));
}
