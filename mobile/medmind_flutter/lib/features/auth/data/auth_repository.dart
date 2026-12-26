import '../../../core/config/app_config.dart';
import '../../../core/network/api_exception.dart';
import '../../../core/session/session_kind.dart';
import '../../../core/storage/token_storage.dart';
import 'auth_models.dart';
import 'auth_remote_data_source.dart';

/// Single entry point for auth. Throws [ApiException] only.
class AuthRepository {
  AuthRepository(this._remote, this._tokens);
  final AuthRemoteDataSource _remote;
  final TokenStorage _tokens;

  Future<bool> hasSession() async =>
      _tokens.hasSession(SessionKind.patient);

  Future<T> _guard<T>(Future<T> Function() f) async {
    try {
      return await f();
    } catch (e) {
      throw ApiException.from(e);
    }
  }

  /// Logs in, stores tokens, returns the profile.
  Future<Patient> login(String nationalId, String password) => _guard(() async {
        // Preview builds only: the session is built here, with no network call
        // and no stored token, so a reload lands back on the sign-in screen.
        if (AppConfig.demoLogin) return demoPatient;
        final t = await _remote.login(nationalId, password);
        await _tokens.save(access: t.accessToken, refresh: t.refreshToken);
        return _remote.me();
      });

  /// The patient the demo sign-in returns. Demo data, labelled everywhere.
  static const Patient demoPatient = Patient(
    patientId: 'demo-patient',
    displayName: 'مريض تجريبي',
    displayNameEn: 'Demo patient',
    dateOfBirth: '1996-04-12',
    maskedNationalId: '••••••••1234',
    identityState: 'identity_verified',
  );

  Future<void> register(String nationalId, String phone, String password) =>
      _guard(() => _remote.register(nationalId, phone, password));

  Future<String> verify(String nationalId, String code, String password) =>
      _guard(() => _remote.verify(nationalId, code, password));

  Future<void> requestPasswordReset(String nationalId) =>
      _guard(() => _remote.requestPasswordReset(nationalId));

  Future<void> confirmPasswordReset(
          String nationalId, String code, String newPassword) =>
      _guard(() => _remote.confirmPasswordReset(nationalId, code, newPassword));

  /// Used on app start: loads the profile with the stored session
  /// (the client refreshes an expired access token by itself).
  Future<Patient> restoreSession() => _guard(_remote.me);

  Future<Patient> me() => _guard(_remote.me);

  /// Best effort: local tokens are cleared even if the server call fails.
  Future<void> logout() async {
    try {
      await _remote.logout();
    } catch (_) {}
    await _tokens.clear();
  }

  Future<void> clearLocal() => _tokens.clear();
}
