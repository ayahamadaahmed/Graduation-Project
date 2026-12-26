import 'package:equatable/equatable.dart';

class AuthTokens extends Equatable {
  const AuthTokens({
    required this.accessToken,
    required this.refreshToken,
    required this.expiresIn,
    required this.refreshExpiresIn,
    required this.identityState,
  });

  factory AuthTokens.fromJson(Map<String, dynamic> j) => AuthTokens(
        accessToken: j['access_token'] as String,
        refreshToken: j['refresh_token'] as String,
        expiresIn: (j['expires_in'] as num).toInt(),
        refreshExpiresIn: (j['refresh_expires_in'] as num).toInt(),
        identityState: j['identity_state'] as String,
      );

  final String accessToken;
  final String refreshToken;
  final int expiresIn;
  final int refreshExpiresIn;

  /// unverified | contact_verified | identity_verified | suspended
  final String identityState;

  @override
  List<Object?> get props => [accessToken, refreshToken, identityState];
}

/// GET /api/v1/patients/me (PatientMeOut). providers/contacts are kept raw
/// until their schemas are needed.
class Patient extends Equatable {
  const Patient({
    required this.patientId,
    required this.displayName,
    required this.displayNameEn,
    required this.dateOfBirth,
    required this.maskedNationalId,
    required this.identityState,
    this.providers = const [],
    this.contacts = const [],
  });

  factory Patient.fromJson(Map<String, dynamic> j) => Patient(
        patientId: j['patient_id'].toString(),
        displayName: j['display_name'] as String?,
        displayNameEn: j['display_name_en'] as String?,
        dateOfBirth: j['date_of_birth'] as String?,
        maskedNationalId: (j['masked_national_id'] ?? '').toString(),
        identityState: (j['identity_state'] ?? '').toString(),
        providers: (j['providers'] as List?) ?? const [],
        contacts: (j['contacts'] as List?) ?? const [],
      );

  final String patientId;
  final String? displayName;
  final String? displayNameEn;
  final String? dateOfBirth;
  final String maskedNationalId;
  final String identityState;
  final List<dynamic> providers;
  final List<dynamic> contacts;

  String get name => displayName ?? displayNameEn ?? '';

  @override
  List<Object?> get props => [patientId, maskedNationalId, identityState];
}
