import 'package:equatable/equatable.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../network/api_exception.dart';

/// Result of a repository read. [demo] is true when the data is demo data,
/// so screens can label it.
class Result<T> {
  const Result(this.data, {this.demo = false});
  final T data;
  final bool demo;
}

enum LoadStatus { loading, ready, error }

class Load<T> extends Equatable {
  const Load({this.status = LoadStatus.loading, this.data, this.demo = false, this.error});
  final LoadStatus status;
  final T? data;
  final bool demo;
  final ApiException? error;

  bool get isLoading => status == LoadStatus.loading;
  bool get isReady => status == LoadStatus.ready;
  bool get isError => status == LoadStatus.error;

  @override
  List<Object?> get props => [status, data, demo, error?.code];
}

/// Generic one-shot loader used by most read-only screens.
class LoadCubit<T> extends Cubit<Load<T>> {
  LoadCubit(this._fetch, {bool autoLoad = true}) : super(const Load()) {
    if (autoLoad) load();
  }

  final Future<Result<T>> Function() _fetch;

  Future<void> load({bool silent = false}) async {
    if (!silent || state.data == null) emit(const Load());
    try {
      final r = await _fetch();
      if (isClosed) return;
      emit(Load(status: LoadStatus.ready, data: r.data, demo: r.demo));
    } catch (e) {
      if (isClosed) return;
      emit(Load(status: LoadStatus.error, error: ApiException.from(e)));
    }
  }
}
