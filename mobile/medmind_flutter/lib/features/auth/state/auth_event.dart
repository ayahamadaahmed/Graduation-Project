import 'package:equatable/equatable.dart';

sealed class AuthEvent extends Equatable {
  const AuthEvent();
  @override
  List<Object?> get props => [];
}

class AuthStarted extends AuthEvent {
  const AuthStarted();
}

class LoginSubmitted extends AuthEvent {
  const LoginSubmitted(this.nationalId, this.password);
  final String nationalId;
  final String password;
  @override
  List<Object?> get props => [nationalId, password];
}

class RegisterSubmitted extends AuthEvent {
  const RegisterSubmitted(this.nationalId, this.phone, this.password);
  final String nationalId;
  final String phone;
  final String password;
  @override
  List<Object?> get props => [nationalId, phone, password];
}

class VerifySubmitted extends AuthEvent {
  const VerifySubmitted(this.nationalId, this.code, this.password);
  final String nationalId;
  final String code;
  final String password;
  @override
  List<Object?> get props => [nationalId, code, password];
}

class PasswordResetRequested extends AuthEvent {
  const PasswordResetRequested(this.nationalId);
  final String nationalId;
  @override
  List<Object?> get props => [nationalId];
}

class PasswordResetConfirmed extends AuthEvent {
  const PasswordResetConfirmed(this.nationalId, this.code, this.newPassword);
  final String nationalId;
  final String code;
  final String newPassword;
  @override
  List<Object?> get props => [nationalId, code, newPassword];
}

class ErrorDismissed extends AuthEvent {
  const ErrorDismissed();
}

/// User tapped "Sign in" on the session-ended screen.
class SessionEndedAcknowledged extends AuthEvent {
  const SessionEndedAcknowledged();
}

class ProfileRefreshed extends AuthEvent {
  const ProfileRefreshed();
}

class LogoutRequested extends AuthEvent {
  const LogoutRequested();
}

class SessionExpired extends AuthEvent {
  const SessionExpired();
}
