import 'package:equatable/equatable.dart';

import '../../../core/network/api_exception.dart';
import '../data/staff_auth_models.dart';

enum StaffAuthStatus {
  unknown,
  unauthenticated,
  mfaRequired,
  enrollmentRequired,
  authenticated,
  denied,
  offline,
  serverError,
  sessionEnded,
}

class StaffAuthState extends Equatable {
  const StaffAuthState({
    this.status = StaffAuthStatus.unknown,
    this.profile,
    this.tenant,
    this.mfaToken,
    this.enrollment,
    this.busy = false,
    this.error,
    this.invitation,
  });

  final StaffAuthStatus status;
  final StaffProfile? profile;
  final String? tenant;
  final String? mfaToken;
  final MfaEnrollment? enrollment;
  final bool busy;
  final ApiException? error;
  final InvitationResult? invitation;

  String? get role => profile?.role;
  String? get doctorId => profile?.doctorId;

  StaffAuthState copyWith({
    StaffAuthStatus? status,
    StaffProfile? profile,
    String? tenant,
    String? mfaToken,
    MfaEnrollment? enrollment,
    bool? busy,
    ApiException? error,
    InvitationResult? invitation,
    bool clearError = false,
    bool clearMfa = false,
    bool clearEnrollment = false,
  }) =>
      StaffAuthState(
        status: status ?? this.status,
        profile: profile ?? this.profile,
        tenant: tenant ?? this.tenant,
        mfaToken: clearMfa ? null : (mfaToken ?? this.mfaToken),
        enrollment: clearEnrollment ? null : (enrollment ?? this.enrollment),
        busy: busy ?? this.busy,
        error: clearError ? null : (error ?? this.error),
        invitation: invitation ?? this.invitation,
      );

  @override
  List<Object?> get props =>
      [status, profile, tenant, mfaToken, enrollment, busy, error?.code, invitation];
}
