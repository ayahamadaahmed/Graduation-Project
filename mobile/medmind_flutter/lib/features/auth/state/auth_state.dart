import 'package:equatable/equatable.dart';

import '../../../core/network/api_exception.dart';
import '../data/auth_models.dart';

/// unknown: bootstrapping (splash). offline / serverError: bootstrap failed.
/// sessionEnded: tokens could not be refreshed while signed in.
enum AuthStatus {
  unknown,
  unauthenticated,
  authenticated,
  offline,
  serverError,
  sessionEnded,
}

/// One-shot UI signal for screens (navigate / show a message).
enum AuthSignal { none, registerAccepted, verified, resetRequested, resetDone }

class AuthState extends Equatable {
  const AuthState({
    this.status = AuthStatus.unknown,
    this.patient,
    this.busy = false,
    this.error,
    this.signal = AuthSignal.none,
    this.nonce = 0,
  });

  final AuthStatus status;
  final Patient? patient;
  final bool busy;
  final ApiException? error;
  final AuthSignal signal;
  final int nonce;

  AuthState copyWith({
    AuthStatus? status,
    Patient? patient,
    bool clearPatient = false,
    bool? busy,
    ApiException? error,
    bool clearError = false,
    AuthSignal signal = AuthSignal.none,
  }) =>
      AuthState(
        status: status ?? this.status,
        patient: clearPatient ? null : (patient ?? this.patient),
        busy: busy ?? this.busy,
        error: clearError ? null : (error ?? this.error),
        signal: signal,
        nonce: nonce + 1,
      );

  @override
  List<Object?> get props => [status, patient, busy, error, signal, nonce];
}
