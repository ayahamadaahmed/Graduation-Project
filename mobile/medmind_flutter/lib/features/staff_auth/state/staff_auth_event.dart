import 'package:equatable/equatable.dart';

abstract class StaffAuthEvent extends Equatable {
  const StaffAuthEvent();
  @override
  List<Object?> get props => const [];
}

class StaffAuthStarted extends StaffAuthEvent {
  const StaffAuthStarted();
}

class StaffSignInSubmitted extends StaffAuthEvent {
  const StaffSignInSubmitted({
    required this.tenantCode,
    required this.email,
    required this.password,
    this.demoRole,
  });
  final String tenantCode, email, password;

  /// Preview builds only: the role picked on the demo sign-in.
  final String? demoRole;
  @override
  List<Object?> get props => [tenantCode, email, password, demoRole];
}

class StaffMfaSubmitted extends StaffAuthEvent {
  const StaffMfaSubmitted(this.code);
  final String code;
  @override
  List<Object?> get props => [code];
}

class StaffMfaCancelled extends StaffAuthEvent {
  const StaffMfaCancelled();
}

class StaffTotpEnrollRequested extends StaffAuthEvent {
  const StaffTotpEnrollRequested();
}

class StaffTotpConfirmed extends StaffAuthEvent {
  const StaffTotpConfirmed(this.code);
  final String code;
  @override
  List<Object?> get props => [code];
}

class StaffInvitationSubmitted extends StaffAuthEvent {
  const StaffInvitationSubmitted({required this.token, required this.password});
  final String token, password;
  @override
  List<Object?> get props => [token, password];
}

class StaffLogoutRequested extends StaffAuthEvent {
  const StaffLogoutRequested();
}

class StaffSessionExpired extends StaffAuthEvent {
  const StaffSessionExpired();
}

class StaffErrorDismissed extends StaffAuthEvent {
  const StaffErrorDismissed();
}

class StaffDenialAcknowledged extends StaffAuthEvent {
  const StaffDenialAcknowledged();
}
