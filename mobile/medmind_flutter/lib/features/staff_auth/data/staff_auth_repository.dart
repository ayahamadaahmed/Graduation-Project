import '../../../core/config/app_config.dart';
import '../../../core/network/api_exception.dart';
import '../../../core/session/session_kind.dart';
import '../../../core/storage/token_storage.dart';
import 'staff_auth_models.dart';
import 'staff_auth_remote_data_source.dart';

/// Staff sign-in, MFA, invitation and session restore. Throws [ApiException].
class StaffAuthRepository {
  StaffAuthRepository(this._remote, this._tokens);
  final StaffAuthRemoteDataSource _remote;
  final TokenStorage _tokens;

  Future<bool> hasSession() => _tokens.hasSession(SessionKind.staff);

  /// The role the demo sign-in picked. Preview builds only.
  String? _demoRole;

  Future<String?> get tenant => _tokens.tenantId;

  /// Sign in. Two backend shapes are handled: a 200 that already carries the
  /// session (with mfa_verified / mfa_enrollment_required flags), and a 401
  /// that carries MFA_REQUIRED plus an mfa_token.
  Future<StaffLoginOutcome> login({
    required String tenantCode,
    required String email,
    required String password,
    String? demoRole,
  }) async {
    // Preview builds only (--dart-define=DEMO_LOGIN=true): the session is
    // built here from the role the person picked. No network call, no MFA,
    // and no token is stored, so a reload lands back on the sign-in screen.
    if (AppConfig.demoLogin) {
      final role = (demoRole == null || demoRole.isEmpty)
          ? StaffRole.doctor
          : demoRole;
      _demoRole = role;
      return StaffLoginOutcome(
        session: StaffSession(
          accessToken: 'demo-session',
          userId: 'demo-staff',
          membershipId: 'demo-membership',
          providerId: 'demo-provider',
          role: role,
          mfaVerified: true,
        ),
      );
    }
    final code = tenantCode.trim();
    try {
      final s = await _remote.login(
          tenant: code, email: email, password: password);
      await _tokens.saveSession(
        kind: SessionKind.staff,
        access: s.accessToken,
        refresh: s.refreshToken,
        tenantId: code,
        staff: s.toStorage(),
      );
      if (s.mfaVerified) return StaffLoginOutcome(session: s);
      return StaffLoginOutcome(session: s, mfaToken: s.accessToken);
    } on ApiException catch (e) {
      final token = e.details['mfa_token']?.toString();
      if (token != null && token.isNotEmpty) {
        await _tokens.saveSession(
          kind: SessionKind.staff,
          access: token,
          tenantId: code,
          staff: {'role': '', 'mfa_pending': true},
        );
        return StaffLoginOutcome(
          session: StaffSession(
            accessToken: token,
            userId: '',
            membershipId: '',
            providerId: '',
            role: '',
          ),
          mfaToken: token,
        );
      }
      rethrow;
    }
  }

  Future<StaffSession> verifyMfa({
    required String mfaToken,
    required String code,
  }) async {
    final tenant = await _tokens.tenantId ?? '';
    final s = await _remote.verifyMfa(
        tenant: tenant, mfaToken: mfaToken, code: code);
    await _tokens.saveSession(
      kind: SessionKind.staff,
      access: s.accessToken,
      refresh: s.refreshToken,
      tenantId: tenant,
      staff: s.toStorage(),
    );
    return s;
  }

  Future<MfaEnrollment> enrollTotp() => _remote.enrollTotp();

  Future<void> confirmTotp(String code) => _remote.confirmTotp(code);

  Future<InvitationResult> acceptInvitation({
    required String token,
    required String password,
  }) =>
      _remote.acceptInvitation(token: token, password: password);

  /// Profile of the signed-in staff member, used on launch and after MFA.
  Future<StaffProfile> me() async {
    if (AppConfig.demoLogin) {
      final role = _demoRole ?? StaffRole.doctor;
      return StaffProfile(
        userId: 'demo-staff',
        membershipId: 'demo-membership',
        providerId: 'demo-provider',
        role: role,
        doctorId: role == StaffRole.doctor ? 'demo-doctor' : null,
      );
    }
    final profile = await _remote.me(tenant: await _tokens.tenantId);
    final stored = await _tokens.staffProfile;
    final merged = <String, dynamic>{
      ...?stored,
      'role': profile.role,
      'doctor_id': profile.doctorId,
    };
    await _tokens.saveSession(
      kind: SessionKind.staff,
      access: (await _tokens.accessToken) ?? '',
      tenantId: await _tokens.tenantId,
      staff: merged,
    );
    return profile;
  }

  Future<void> logout() async {
    try {
      await _remote.logout();
    } catch (_) {
      // The session is dropped locally either way.
    }
    await _tokens.clear();
  }

  Future<void> clearLocal() => _tokens.clear();
}
