import 'dart:async';

import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../core/network/api_exception.dart';
import '../data/auth_repository.dart';
import 'auth_event.dart';
import 'auth_state.dart';

class AuthBloc extends Bloc<AuthEvent, AuthState> {
  AuthBloc(this._repo, {Stream<void>? sessionExpired})
      : super(const AuthState()) {
    on<AuthStarted>(_onStarted);
    on<LoginSubmitted>(_onLogin);
    on<RegisterSubmitted>(_onRegister);
    on<VerifySubmitted>(_onVerify);
    on<ProfileRefreshed>(_onProfile);
    on<LogoutRequested>(_onLogout);
    on<SessionExpired>(_onExpired);
    on<PasswordResetRequested>(_onResetRequest);
    on<PasswordResetConfirmed>(_onResetConfirm);
    on<ErrorDismissed>((e, emit) => emit(state.copyWith(clearError: true)));
    on<SessionEndedAcknowledged>((e, emit) =>
        emit(state.copyWith(status: AuthStatus.unauthenticated)));
    _sub = sessionExpired?.listen((_) => add(const SessionExpired()));
  }

  final AuthRepository _repo;
  StreamSubscription<void>? _sub;

  Future<void> _onStarted(AuthStarted e, Emitter<AuthState> emit) async {
    emit(state.copyWith(status: AuthStatus.unknown, clearError: true));
    if (!await _repo.hasSession()) {
      emit(state.copyWith(status: AuthStatus.unauthenticated));
      return;
    }
    try {
      final p = await _repo.restoreSession();
      emit(state.copyWith(status: AuthStatus.authenticated, patient: p));
    } on ApiException catch (err) {
      if (err.isNetwork) {
        emit(state.copyWith(status: AuthStatus.offline, error: err));
      } else if (err.isServerError) {
        emit(state.copyWith(status: AuthStatus.serverError, error: err));
      } else {
        // 401/403: the client already tried a refresh.
        await _repo.clearLocal();
        emit(state.copyWith(status: AuthStatus.sessionEnded));
      }
    }
  }

  Future<void> _onLogin(LoginSubmitted e, Emitter<AuthState> emit) async {
    emit(state.copyWith(busy: true, clearError: true));
    try {
      final p = await _repo.login(e.nationalId, e.password);
      emit(state.copyWith(
          status: AuthStatus.authenticated, patient: p, busy: false));
    } on ApiException catch (err) {
      emit(state.copyWith(busy: false, error: err));
    }
  }

  Future<void> _onRegister(RegisterSubmitted e, Emitter<AuthState> emit) async {
    emit(state.copyWith(busy: true, clearError: true));
    try {
      await _repo.register(e.nationalId, e.phone, e.password);
      emit(state.copyWith(busy: false, signal: AuthSignal.registerAccepted));
    } on ApiException catch (err) {
      emit(state.copyWith(busy: false, error: err));
    }
  }

  Future<void> _onVerify(VerifySubmitted e, Emitter<AuthState> emit) async {
    emit(state.copyWith(busy: true, clearError: true));
    try {
      await _repo.verify(e.nationalId, e.code, e.password);
      emit(state.copyWith(busy: false, signal: AuthSignal.verified));
    } on ApiException catch (err) {
      emit(state.copyWith(busy: false, error: err));
    }
  }

  Future<void> _onProfile(ProfileRefreshed e, Emitter<AuthState> emit) async {
    try {
      final p = await _repo.me();
      emit(state.copyWith(patient: p));
    } on ApiException catch (err) {
      emit(state.copyWith(error: err));
    }
  }

  Future<void> _onLogout(LogoutRequested e, Emitter<AuthState> emit) async {
    emit(state.copyWith(busy: true));
    await _repo.logout();
    emit(state.copyWith(
      status: AuthStatus.unauthenticated,
      clearPatient: true,
      busy: false,
      clearError: true,
    ));
  }

  Future<void> _onResetRequest(
      PasswordResetRequested e, Emitter<AuthState> emit) async {
    emit(state.copyWith(busy: true, clearError: true));
    try {
      await _repo.requestPasswordReset(e.nationalId);
      emit(state.copyWith(busy: false, signal: AuthSignal.resetRequested));
    } on ApiException catch (err) {
      emit(state.copyWith(busy: false, error: err));
    }
  }

  Future<void> _onResetConfirm(
      PasswordResetConfirmed e, Emitter<AuthState> emit) async {
    emit(state.copyWith(busy: true, clearError: true));
    try {
      await _repo.confirmPasswordReset(e.nationalId, e.code, e.newPassword);
      emit(state.copyWith(busy: false, signal: AuthSignal.resetDone));
    } on ApiException catch (err) {
      emit(state.copyWith(busy: false, error: err));
    }
  }

  Future<void> _onExpired(SessionExpired e, Emitter<AuthState> emit) async {
    final wasIn = state.status == AuthStatus.authenticated;
    emit(state.copyWith(
      status: wasIn ? AuthStatus.sessionEnded : AuthStatus.unauthenticated,
      clearPatient: true,
      busy: false,
    ));
  }

  @override
  Future<void> close() {
    _sub?.cancel();
    return super.close();
  }
}
