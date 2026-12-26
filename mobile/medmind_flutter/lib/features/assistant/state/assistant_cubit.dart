import 'package:equatable/equatable.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../core/network/api_exception.dart';
import '../data/assistant_gateway.dart';
import '../data/assistant_models.dart';

abstract class AssistantState extends Equatable {
  const AssistantState();
  @override
  List<Object?> get props => const [];
}

class AssistantIdle extends AssistantState {
  const AssistantIdle();
}

class AssistantLoading extends AssistantState {
  const AssistantLoading();
}

class AssistantReady extends AssistantState {
  const AssistantReady(this.messages, {this.sending = false});
  final List<ChatMessage> messages;
  final bool sending;

  AssistantReady copyWith({List<ChatMessage>? messages, bool? sending}) =>
      AssistantReady(messages ?? this.messages, sending: sending ?? this.sending);

  @override
  List<Object?> get props => [messages, sending];
}

class AssistantUnavailable extends AssistantState {
  const AssistantUnavailable(this.reason);
  final String reason;
  @override
  List<Object?> get props => [reason];
}

class AssistantFailure extends AssistantState {
  const AssistantFailure(this.error, {this.messages = const []});
  final ApiException error;
  final List<ChatMessage> messages;
  @override
  List<Object?> get props => [error.code, error.statusCode, messages];
}

/// Keeps the conversation and the send loop. The UI only knows these states.
class AssistantCubit extends Cubit<AssistantState> {
  AssistantCubit(this._gateway) : super(const AssistantIdle());

  final AssistantGateway _gateway;
  List<ChatMessage> _messages = const [];
  int _seq = 0;

  List<ChatMessage> get messages => _messages;

  Future<void> start() async {
    emit(const AssistantLoading());
    try {
      _messages = await _gateway.history();
      emit(AssistantReady(_messages));
    } catch (e) {
      final ex = ApiException.from(e);
      if (ex.code == 'assistant-not-configured') {
        emit(const AssistantUnavailable('assistant-not-configured'));
      } else {
        emit(AssistantFailure(ex));
      }
    }
  }

  Future<void> send(String text) async {
    final trimmed = text.trim();
    if (trimmed.isEmpty) return;
    final mine = ChatMessage(
      id: 'local-${_seq++}',
      role: ChatRole.user,
      text: trimmed,
      createdAt: DateTime.now(),
    );
    _messages = [..._messages, mine];
    emit(AssistantReady(_messages, sending: true));
    try {
      final reply = await _gateway.send(trimmed);
      _messages = [..._messages.where((m) => m.id != mine.id), mine, reply];
      emit(AssistantReady(_messages));
    } catch (e) {
      final ex = ApiException.from(e);
      if (ex.code == 'assistant-not-configured') {
        emit(const AssistantUnavailable('assistant-not-configured'));
        return;
      }
      // Keep the patient's message with a retry affordance.
      _messages = _messages.map((m) => m.id == mine.id ? m.copyWith(failed: true) : m).toList();
      emit(AssistantFailure(ex, messages: _messages));
    }
  }

  /// Retry the last message that failed.
  Future<void> retryLast() async {
    final failed = _messages.where((m) => m.failed && m.role == ChatRole.user).toList();
    if (failed.isEmpty) return;
    final last = failed.last;
    _messages = _messages.where((m) => m.id != last.id).toList();
    await send(last.text);
  }

  Future<void> newConversation() async {
    _messages = const [];
    emit(const AssistantLoading());
    emit(AssistantReady(const []));
  }

  void removeLocal(String id) {
    _messages = _messages.where((m) => m.id != id).toList();
    emit(AssistantReady(_messages));
  }
}
