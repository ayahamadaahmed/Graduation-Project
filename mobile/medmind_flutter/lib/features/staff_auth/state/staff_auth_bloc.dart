import 'dart:async';

import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../core/network/api_exception.dart';
import '../../../core/session/session_kind.dart';
import '../data/staff_auth_repository.dart';
import 'staff_auth_event.dart';
import 'staff_auth_state.dart';

class StaffAuthBloc extends Bloc<StaffAuthEvent, StaffAuthState> {
  StaffAuthBloc(this._repo, {Stream<SessionKind>? sessionExpired})
      : super(const StaffAuthState()) {
    on<StaffAuthStarted>(_onStarted);
    on<StaffSignInSubmitted>(_onSignIn);
    on<StaffMfaSubmitted>(_onMfa);
    on<StaffMfaCancelled>(_onMfaCancelled);
    on<StaffTotpEnrollRequested>(_onEnroll);
    on<StaffTotpConfirmed>(_onConfirm);
    on<StaffInvitationSubmitted>(_onInvitation);
    on<StaffLogoutRequested>(_onLogout);
    on<StaffSessionExpired>(_onExpired);
    on<StaffErrorDismissed>(
        (e, emit) => emit(state.copyWith(clearError: true)));
    on<StaffDenialAcknowledged>(
        (e, emit) => emit(state.copyWith(status: StaffAuthStatus.unauthenticated)));
    _sub = sessionExpired
        ?.where((k) => k == SessionKind.staff)
        .listen((_) => add(const StaffSessionExpired()));
  }

  final StaffAuthRepository _repo;
  StreamSubscription<SessionKind>? _sub;

  @override
  Future<void> close() {
    _sub?.cancel();
    return super.close();
  }

  Future<void> _onStarted(StaffAuthStarted e, Emitter<StaffAuthState> emit) async {
    emit(state.copyWith(status: StaffAuthStatus.unknown, clearError: true));
    if (!await _repo.hasSession()) {
      emit(state.copyWith(status: StaffAuthStatus.unauthenticated));
      return;
    }
    try {
      final profile = await _repo.me();
      if (!StaffRole.canUseStaffApp(profile.role)) {
        emit(state.copyWith(status: StaffAuthStatus.denied, profile: profile));
        return;
      }
      emit(state.copyWith(
        status: StaffAuthStatus.authenticated,
        profile: profile,
        tenant: await _repo.tenant,
      ));
    } on ApiException catch (err) {
      if (err.isNetwork) {
        emit(state.copyWith(status: StaffAuthStatus.offline, error: err));
      } else if (err.isServerError) {
        emit(state.copyWith(status: StaffAuthStatus.serverError, error: err));
      } else {
        await _repo.clearLocal();
        emit(state.copyWith(status: StaffAuthStatus.sessionEnded));
      }
    }
  }

  Future<void> _onSignIn(
      StaffSignInSubmitted e, Emitter<StaffAuthState> emit) async {
    emit(state.copyWith(busy: true, clearError: true, clearMfa: true));
    try {
      final out = await _repo.login(
        tenantCode: e.tenantCode,
        email: e.email,
        password: e.password,
        demoRole: e.demoRole,
      );
      if (!out.needsMfa) {
        final profile = await _repo.me();
        if (!StaffRole.canUseStaffApp(profile.role)) {
          emit(state.copyWith(
              busy: false, status: StaffAuthStatus.denied, profile: profile));
          return;
        }
        emit(state.copyWith(
          busy: false,
          status: StaffAuthStatus.authenticated,
          profile: profile,
          tenant: e.tenantCode.trim(),
        ));
        return;
      }
      emit(state.copyWith(
        busy: false,
        status: out.session.mfaEnrollmentRequired
            ? StaffAuthStatus.enrollmentRequired
            : StaffAuthStatus.mfaRequired,
        mfaToken: out.mfaToken,
        tenant: e.tenantCode.trim(),
      ));
    } on ApiException catch (err) {
      emit(state.copyWith(busy: false, error: err));
    }
  }

  Future<void> _onMfa(StaffMfaSubmitted e, Emitter<StaffAuthState> emit) async {
    final token = state.mfaToken;
    if (token == null) return;
    emit(state.copyWith(busy: true, clearError: true));
    try {
      await _repo.verifyMfa(mfaToken: token, code: e.code);
      final profile = await _repo.me();
      if (!StaffRole.canUseStaffApp(profile.role)) {
        emit(state.copyWith(
            busy: false, status: StaffAuthStatus.denied, profile: profile));
        return;
      }
      emit(state.copyWith(
        busy: false,
        status: StaffAuthStatus.authenticated,
        profile: profile,
        clearMfa: true,
        clearEnrollment: true,
      ));
    } on ApiException catch (err) {
      emit(state.copyWith(busy: false, error: err));
    }
  }

  void _onMfaCancelled(StaffMfaCancelled e, Emitter<StaffAuthState> emit) {
    emit(state.copyWith(
      status: StaffAuthStatus.unauthenticated,
      clearMfa: true,
      clearEnrollment: true,
      clearError: true,
    ));
  }

  Future<void> _onEnroll(
      StaffTotpEnrollRequested e, Emitter<StaffAuthState> emit) async {
    emit(state.copyWith(busy: true, clearError: true));
    try {
      final enrollment = await _repo.enrollTotp();
      emit(state.copyWith(busy: false, enrollment: enrollment));
    } on ApiException catch (err) {
      emit(state.copyWith(busy: false, error: err));
    }
  }

  Future<void> _onConfirm(
      StaffTotpConfirmed e, Emitter<StaffAuthState> emit) async {
    emit(state.copyWith(busy: true, clearError: true));
    try {
      await _repo.confirmTotp(e.code);
      emit(state.copyWith(
          busy: false,
          status: StaffAuthStatus.mfaRequired,
          clearEnrollment: true));
    } on ApiException catch (err) {
      emit(state.copyWith(busy: false, error: err));
    }
  }

  Future<void> _onInvitation(
      StaffInvitationSubmitted e, Emitter<StaffAuthState> emit) async {
    emit(state.copyWith(busy: true, clearError: true));
    try {
      final result = await _repo.acceptInvitation(
          token: e.token, password: e.password);
      emit(state.copyWith(busy: false, invitation: result));
    } on ApiException catch (err) {
      emit(state.copyWith(busy: false, error: err));
    }
  }

  Future<void> _onLogout(
      StaffLogoutRequested e, Emitter<StaffAuthState> emit) async {
    emit(state.copyWith(busy: true));
    await _repo.logout();
    emit(const StaffAuthState(status: StaffAuthStatus.unauthenticated));
  }

  void _onExpired(StaffSessionExpired e, Emitter<StaffAuthState> emit) {
    emit(const StaffAuthState(status: StaffAuthStatus.sessionEnded));
  }
}
