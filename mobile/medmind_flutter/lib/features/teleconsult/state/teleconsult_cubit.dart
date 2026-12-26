import 'package:equatable/equatable.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../core/network/api_exception.dart';
import '../data/teleconsult_models.dart';
import '../data/teleconsult_repository.dart';

/// Every state the waiting room and the call screen can be in. There is no
/// "pretend connected" state: connecting only follows a real room token.
abstract class TeleconsultState extends Equatable {
  const TeleconsultState();
  @override
  List<Object?> get props => const [];
}

class TeleconsultIdle extends TeleconsultState {
  const TeleconsultIdle();
}

class TeleconsultLoading extends TeleconsultState {
  const TeleconsultLoading();
}

/// Token in hand, room can be joined.
class TeleconsultReady extends TeleconsultState {
  const TeleconsultReady(this.access);
  final TeleconsultAccess access;
  @override
  List<Object?> get props => [access.roomName, access.livekitUrl];
}

/// The patient has not decided about recording yet (or declined).
class TeleconsultNeedsConsent extends TeleconsultState {
  const TeleconsultNeedsConsent(this.status, {this.saving = false});
  final ConsentStatus status;
  final bool saving;
  @override
  List<Object?> get props => [status, saving];
}

class TeleconsultConnecting extends TeleconsultState {
  const TeleconsultConnecting(this.access);
  final TeleconsultAccess access;
  @override
  List<Object?> get props => [access.roomName];
}

class TeleconsultConnected extends TeleconsultState {
  const TeleconsultConnected(this.access);
  final TeleconsultAccess access;
  @override
  List<Object?> get props => [access.roomName];
}

class TeleconsultEnded extends TeleconsultState {
  const TeleconsultEnded(this.seconds);
  final int seconds;
  @override
  List<Object?> get props => [seconds];
}

/// A service we depend on is not there yet. [reason] is a code the screen
/// turns into plain Arabic.
class TeleconsultUnavailable extends TeleconsultState {
  const TeleconsultUnavailable(this.reason);
  final String reason;
  @override
  List<Object?> get props => [reason];
}

class TeleconsultError extends TeleconsultState {
  const TeleconsultError(this.error);
  final ApiException error;
  @override
  List<Object?> get props => [error.code, error.statusCode];
}

/// Drives one visit: consent, token, connection, ending the visit.
class TeleconsultCubit extends Cubit<TeleconsultState> {
  TeleconsultCubit(this._repo, {required this.appointmentId, required this.isDoctor})
      : super(const TeleconsultIdle());

  final TeleconsultRepository _repo;
  final String appointmentId;
  final bool isDoctor;

  ConsentStatus consent = ConsentStatus.pending;
  TeleconsultAccess? access;

  /// Ask for the room. On the patient side this is only allowed after consent.
  Future<void> prepare() async {
    emit(const TeleconsultLoading());
    try {
      consent = await _repo.consentStatus(appointmentId);
    } catch (e) {
      final ex = ApiException.from(e);
      if (ex.code == 'video-not-enabled') {
        emit(TeleconsultUnavailable(ex.code));
        return;
      }
      // Consent is not readable: fall through and let the token call decide.
      consent = ConsentStatus.pending;
    }
    if (!isDoctor && consent != ConsentStatus.accepted) {
      emit(TeleconsultNeedsConsent(consent));
      return;
    }
    await _fetchToken();
  }

  /// The patient answers the recording consent card.
  Future<void> answerConsent(bool accepted) async {
    emit(TeleconsultNeedsConsent(consent, saving: true));
    try {
      await _repo.setConsent(appointmentId, accepted);
      consent = accepted ? ConsentStatus.accepted : ConsentStatus.declined;
      if (!accepted) {
        emit(TeleconsultNeedsConsent(consent));
        return;
      }
      await _fetchToken();
    } catch (e) {
      final ex = ApiException.from(e);
      emit(ex.code == 'video-not-enabled'
          ? TeleconsultUnavailable(ex.code)
          : TeleconsultError(ex));
    }
  }

  Future<void> _fetchToken() async {
    emit(const TeleconsultLoading());
    try {
      access = await _repo.token(appointmentId);
      emit(TeleconsultReady(access!));
    } catch (e) {
      final ex = ApiException.from(e);
      emit(ex.code == 'video-not-enabled' || ex.code == 'video-not-confirmed'
          ? TeleconsultUnavailable(ex.code)
          : TeleconsultError(ex));
    }
  }

  void connecting() {
    if (access != null) emit(TeleconsultConnecting(access!));
  }

  void connected() {
    if (access != null) emit(TeleconsultConnected(access!));
  }

  void failed(ApiException e) => emit(TeleconsultError(e));

  /// Doctor ends the visit; the patient leaving must not call this.
  Future<void> endVisit(int seconds) async {
    try {
      await _repo.end(appointmentId, seconds);
    } catch (_) {
      // The visit still ends locally; the backend can reconcile later.
    }
    if (!isClosed) emit(TeleconsultEnded(seconds));
  }

  void backToConsent() => emit(TeleconsultNeedsConsent(consent));

  void retry() => prepare();
}
