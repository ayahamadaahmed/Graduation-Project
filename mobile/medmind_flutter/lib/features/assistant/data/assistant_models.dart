import 'package:equatable/equatable.dart';

enum ChatRole { user, assistant }

/// One button the assistant can attach to a reply. The app decides what each
/// kind opens; the assistant never controls navigation directly.
class AssistantAction extends Equatable {
  const AssistantAction({required this.kind, required this.label, this.payload = const {}});

  /// link | slots | book | escalate
  final String kind;
  final String label;
  final Map<String, dynamic> payload;

  factory AssistantAction.fromJson(Map<String, dynamic> j) => AssistantAction(
        kind: (j['kind'] ?? 'link').toString(),
        label: (j['label'] ?? '').toString(),
        payload: j['payload'] is Map
            ? Map<String, dynamic>.from(j['payload'] as Map)
            : const {},
      );

  @override
  List<Object?> get props => [kind, label, payload.toString()];
}

class ChatMessage extends Equatable {
  const ChatMessage({
    required this.id,
    required this.role,
    required this.text,
    required this.createdAt,
    this.intent,
    this.actions = const [],
    this.emergency = false,
    this.pending = false,
    this.failed = false,
  });

  final String id;
  final ChatRole role;
  final String text;
  final DateTime createdAt;
  final String? intent;
  final List<AssistantAction> actions;

  /// The assistant flagged a possible emergency: rendered as a warning card.
  final bool emergency;

  /// Optimistic user message still waiting for a reply.
  final bool pending;
  final bool failed;

  factory ChatMessage.fromJson(Map<String, dynamic> j) => ChatMessage(
        id: (j['id'] ?? DateTime.now().microsecondsSinceEpoch.toString()).toString(),
        role: (j['role'] ?? 'assistant').toString() == 'user' ? ChatRole.user : ChatRole.assistant,
        text: (j['text'] ?? j['message'] ?? '').toString(),
        createdAt: DateTime.tryParse((j['created_at'] ?? '').toString()) ?? DateTime.now(),
        intent: j['intent']?.toString(),
        actions: ((j['actions'] as List?) ?? const [])
            .map((e) => AssistantAction.fromJson(Map<String, dynamic>.from(e as Map)))
            .toList(),
        emergency: j['emergency'] == true,
      );

  ChatMessage copyWith({bool? pending, bool? failed}) => ChatMessage(
        id: id,
        role: role,
        text: text,
        createdAt: createdAt,
        intent: intent,
        actions: actions,
        emergency: emergency,
        pending: pending ?? this.pending,
        failed: failed ?? this.failed,
      );

  @override
  List<Object?> get props => [id, role, text, createdAt, emergency, pending, failed, intent];
}

class Conversation extends Equatable {
  const Conversation({required this.id, required this.title, required this.updatedAt});
  final String id;
  final String title;
  final DateTime updatedAt;

  factory Conversation.fromJson(Map<String, dynamic> j) => Conversation(
        id: (j['id'] ?? '').toString(),
        title: (j['title'] ?? '').toString(),
        updatedAt: DateTime.tryParse((j['updated_at'] ?? '').toString()) ?? DateTime.now(),
      );

  @override
  List<Object?> get props => [id, title, updatedAt];
}
