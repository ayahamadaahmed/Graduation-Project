import 'package:dio/dio.dart';

import '../../../core/network/api_client.dart';
import 'staff_auth_models.dart';

/// Raw calls to the staff auth endpoints. Every call carries the organisation
/// code (X-Tenant-ID): at sign-in the code is not stored yet, so it is passed
/// explicitly instead of relying on the client interceptor.
class StaffAuthRemoteDataSource {
  StaffAuthRemoteDataSource(this._api);
  final ApiClient _api;
  Dio get _dio => _api.dio;

  Options _tenant(String tenant) =>
      Options(headers: {'X-Tenant-ID': tenant});

  Future<StaffSession> login({
    required String tenant,
    required String email,
    required String password,
  }) async {
    final r = await _dio.post(
      '/api/v1/auth/login',
      data: {'email': email.trim(), 'password': password},
      options: _tenant(tenant),
    );
    return StaffSession.fromJson(Map<String, dynamic>.from(r.data as Map));
  }

  Future<StaffSession> verifyMfa({
    required String tenant,
    required String mfaToken,
    required String code,
  }) async {
    final r = await _dio.post(
      '/api/v1/auth/mfa/verify',
      data: {'mfa_token': mfaToken, 'code': code},
      options: _tenant(tenant),
    );
    return StaffSession.fromJson(Map<String, dynamic>.from(r.data as Map));
  }

  Future<MfaEnrollment> enrollTotp() async {
    final r = await _dio.post('/api/v1/auth/mfa/totp/enroll');
    return MfaEnrollment.fromJson(Map<String, dynamic>.from(r.data as Map));
  }

  Future<void> confirmTotp(String code) =>
      _dio.post('/api/v1/auth/mfa/totp/confirm', data: {'code': code});

  Future<StaffProfile> me({String? tenant}) async {
    final r = await _dio.get(
      '/api/v1/auth/me',
      options: tenant == null ? null : _tenant(tenant),
    );
    return StaffProfile.fromJson(Map<String, dynamic>.from(r.data as Map));
  }

  Future<InvitationResult> acceptInvitation({
    required String token,
    required String password,
  }) async {
    final r = await _dio.post(
      '/api/v1/invitations/accept',
      data: {'token': token.trim(), 'password': password},
    );
    return InvitationResult.fromJson(Map<String, dynamic>.from(r.data as Map));
  }

  Future<void> logout() => _dio.post('/api/v1/auth/logout');
}
