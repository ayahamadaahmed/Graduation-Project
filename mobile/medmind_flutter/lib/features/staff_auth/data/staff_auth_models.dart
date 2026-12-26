/// Everything the professional side keeps from a successful sign-in.
class StaffSession {
  const StaffSession({
    required this.accessToken,
    required this.userId,
    required this.membershipId,
    required this.providerId,
    required this.role,
    this.refreshToken,
    this.expiresIn,
    this.sessionId,
    this.mfaVerified = false,
    this.mfaEnrollmentRequired = false,
  });

  final String accessToken;
  final String? refreshToken;
  final int? expiresIn;
  final String userId;
  final String membershipId;
  final String providerId;
  final String role;
  final String? sessionId;
  final bool mfaVerified;
  final bool mfaEnrollmentRequired;

  factory StaffSession.fromJson(Map<String, dynamic> m) => StaffSession(
        accessToken: (m['access_token'] ?? '').toString(),
        refreshToken: m['refresh_token']?.toString(),
        expiresIn: int.tryParse('${m['expires_in']}'),
        userId: (m['user_id'] ?? '').toString(),
        membershipId: (m['membership_id'] ?? '').toString(),
        providerId: (m['provider_id'] ?? '').toString(),
        role: (m['role'] ?? '').toString(),
        sessionId: m['session_id']?.toString(),
        mfaVerified: m['mfa_verified'] == true,
        mfaEnrollmentRequired: m['mfa_enrollment_required'] == true,
      );

  Map<String, dynamic> toStorage() => {
        'access_token': accessToken,
        'refresh_token': refreshToken,
        'expires_in': expiresIn,
        'user_id': userId,
        'membership_id': membershipId,
        'provider_id': providerId,
        'role': role,
        'session_id': sessionId,
        'mfa_verified': mfaVerified,
        'mfa_enrollment_required': mfaEnrollmentRequired,
      };
}

/// GET /api/v1/auth/me
class StaffProfile {
  const StaffProfile({
    required this.userId,
    required this.membershipId,
    required this.providerId,
    required this.role,
    this.doctorId,
  });

  final String userId;
  final String membershipId;
  final String providerId;
  final String role;
  final String? doctorId;

  factory StaffProfile.fromJson(Map<String, dynamic> m) => StaffProfile(
        userId: (m['user_id'] ?? '').toString(),
        membershipId: (m['membership_id'] ?? '').toString(),
        providerId: (m['provider_id'] ?? '').toString(),
        role: (m['role'] ?? '').toString(),
        doctorId: m['doctor_id']?.toString(),
      );
}

/// POST /api/v1/auth/mfa/totp/enroll
class MfaEnrollment {
  const MfaEnrollment({required this.secret, required this.otpauthUri});
  final String secret;
  final String otpauthUri;

  factory MfaEnrollment.fromJson(Map<String, dynamic> m) => MfaEnrollment(
        secret: (m['secret'] ?? '').toString(),
        otpauthUri: (m['otpauth_uri'] ?? '').toString(),
      );
}

/// POST /api/v1/invitations/accept
class InvitationResult {
  const InvitationResult({
    required this.userId,
    required this.membershipId,
    required this.providerId,
    required this.role,
  });

  final String userId;
  final String membershipId;
  final String providerId;
  final String role;

  factory InvitationResult.fromJson(Map<String, dynamic> m) => InvitationResult(
        userId: (m['user_id'] ?? '').toString(),
        membershipId: (m['membership_id'] ?? '').toString(),
        providerId: (m['provider_id'] ?? '').toString(),
        role: (m['role'] ?? '').toString(),
      );
}

/// What a sign-in attempt produced: a usable session, or the token that has
/// to be exchanged for a code first.
class StaffLoginOutcome {
  const StaffLoginOutcome({required this.session, this.mfaToken});
  final StaffSession session;
  final String? mfaToken;

  bool get needsMfa => mfaToken != null;
}
