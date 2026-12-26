import 'package:dio/dio.dart';

import '../../../core/network/api_client.dart';
import 'auth_models.dart';

/// Raw calls to the patient auth endpoints. No tenant header needed.
class AuthRemoteDataSource {
  AuthRemoteDataSource(this._api);
  final ApiClient _api;
  Dio get _dio => _api.dio;

  Future<AuthTokens> login(String nationalId, String password) async {
    final r = await _dio.post(
      '/api/v1/patient-auth/login',
      data: {'national_id': nationalId, 'password': password},
    );
    return AuthTokens.fromJson(r.data as Map<String, dynamic>);
  }

  /// Always answers 202, whether or not the account exists.
  Future<void> register(String nationalId, String phone, String password) =>
      _dio.post(
        '/api/v1/patient-auth/register',
        data: {'national_id': nationalId, 'phone': phone, 'password': password},
      );

  /// Returns identity_state of the account.
  Future<String> verify(String nationalId, String code, String password) async {
    final r = await _dio.post(
      '/api/v1/patient-auth/verify',
      data: {'national_id': nationalId, 'code': code, 'password': password},
    );
    return (r.data as Map<String, dynamic>)['identity_state'].toString();
  }

  Future<void> requestPasswordReset(String nationalId) => _dio.post(
        '/api/v1/patient-auth/password-reset/request',
        data: {'national_id': nationalId},
      );

  Future<void> confirmPasswordReset(
          String nationalId, String code, String newPassword) =>
      _dio.post(
        '/api/v1/patient-auth/password-reset/confirm',
        data: {
          'national_id': nationalId,
          'code': code,
          'new_password': newPassword,
        },
      );

  Future<void> logout() => _dio.post('/api/v1/patient-auth/logout');

  Future<Patient> me() async {
    final r = await _dio.get('/api/v1/patients/me');
    return Patient.fromJson(r.data as Map<String, dynamic>);
  }
}
