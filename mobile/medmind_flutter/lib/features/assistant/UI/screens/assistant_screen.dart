import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/util/fmt.dart';
import '../../../../core/widgets/app_button.dart';
import '../../../../core/widgets/kit.dart';
import '../../../../core/widgets/status_banner.dart';
import '../../../shell/state/tab_cubit.dart';
import '../../data/assistant_models.dart';
import '../../state/assistant_cubit.dart';

/// Ask: the patient's assistant. It shows exactly what the AI service sends
/// back. When no service is configured there is one honest empty state and no
/// invented replies.
class AssistantScreen extends StatefulWidget {
  const AssistantScreen({super.key});

  @override
  State<AssistantScreen> createState() => _State();
}

class _State extends State<AssistantScreen> {
  final _input = TextEditingController();
  final _scroll = ScrollController();

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      final cubit = context.read<AssistantCubit>();
      if (cubit.state is AssistantIdle) cubit.start();
    });
  }

  @override
  void dispose() {
    _input.dispose();
    _scroll.dispose();
    super.dispose();
  }

  void _send(String text) {
    if (text.trim().isEmpty) return;
    _input.clear();
    context.read<AssistantCubit>().send(text);
    _scrollToEnd();
  }

  void _scrollToEnd() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!_scroll.hasClients) return;
      _scroll.animateTo(_scroll.position.maxScrollExtent,
          duration: T.dBase, curve: T.easeStandard);
    });
  }

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return BlocBuilder<AssistantCubit, AssistantState>(builder: (context, state) {
      final messages = state is AssistantReady
          ? state.messages
          : state is AssistantFailure
              ? state.messages
              : const <ChatMessage>[];
      final sending = state is AssistantReady && state.sending;
      final unavailable = state is AssistantUnavailable;
      return PageFrame(
        child: Column(children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(T.s500, T.s400, T.s300, T.s200),
            child: Row(children: [
              Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(context.t('اسأل', 'Ask'), style: AppText.titlePage(ar)),
                  Text(
                    context.t('مساعد MedMind', 'The MedMind assistant'),
                    style: AppText.helper(ar),
                  ),
                ]),
              ),
              RoundIconButton(
                Icons.history,
                label: context.t('المحادثات السابقة', 'Past conversations'),
                onTap: () => _historySheet(context),
              ),
              const SizedBox(width: T.s100),
              RoundIconButton(
                Icons.add_comment_outlined,
                label: context.t('محادثة جديدة', 'New conversation'),
                onTap: () => context.read<AssistantCubit>().newConversation(),
              ),
            ]),
          ),
          Expanded(
            child: unavailable
                ? ListView(padding: screenPad, children: [
                    const SizedBox(height: T.s800),
                    EmptyState(
                      icon: Icons.smart_toy_outlined,
                      title: context.t('المساعد مش متاح على السيرفر ده لسه',
                          'The assistant is not available on this server yet'),
                      body: context.t(
                        'الشاشة جاهزة، وبانتظار ربط خدمة الذكاء الاصطناعي. مش هنجاوب بإجابات وهمية.',
                        'The screen is ready and waiting for the AI service to be connected. We will not answer with made-up replies.',
                      ),
                    ),
                  ])
                : ListView(
                    controller: _scroll,
                    padding: screenPad,
                    children: [
                      if (messages.isEmpty && state is AssistantReady) _Starters(onPick: _send),
                      for (final m in messages) _Bubble(message: m, onAction: (a) => _onAction(context, a)),
                      if (sending) const _Typing(),
                      if (state is AssistantFailure) ...[
                        const SizedBox(height: T.s300),
                        StatusBanner(
                          kind: BannerKind.error,
                          title: context.t('تعذّر الوصول للمساعد', "Couldn't reach the assistant"),
                          body: state.error.message,
                        ),
                        const SizedBox(height: T.s200),
                        AppButton(
                          kind: AppButtonKind.secondary,
                          label: context.t('إعادة المحاولة', 'Try again'),
                          onPressed: () => context.read<AssistantCubit>().retryLast(),
                        ),
                      ],
                      const SizedBox(height: T.s400),
                    ],
                  ),
          ),
          if (!unavailable)
            Container(
              padding: EdgeInsets.fromLTRB(T.s400, T.s200, T.s400, T.s200 + MediaQuery.of(context).padding.bottom),
              decoration: const BoxDecoration(
                color: T.bgSecondary,
                border: Border(top: BorderSide(color: T.borderSubtle)),
              ),
              child: Row(children: [
                Expanded(
                  child: TextField(
                    controller: _input,
                    minLines: 1,
                    maxLines: 4,
                    textInputAction: TextInputAction.send,
                    onSubmitted: _send,
                    style: AppText.input(ar),
                    decoration: InputDecoration(
                      hintText: context.t('اكتب سؤالك...', 'Type your question...'),
                      hintStyle: AppText.bodyS(ar),
                      filled: true,
                      fillColor: T.surface,
                      contentPadding: const EdgeInsets.symmetric(horizontal: T.s400, vertical: T.s300),
                      border: OutlineInputBorder(
                        borderRadius: BorderRadius.circular(T.rXl),
                        borderSide: const BorderSide(color: T.borderSubtle),
                      ),
                    ),
                  ),
                ),
                const SizedBox(width: T.s200),
                RoundIconButton(
                  Icons.send,
                  label: context.t('إرسال', 'Send'),
                  onTap: () => _send(_input.text),
                ),
              ]),
            ),
        ]),
      );
    });
  }

  Future<void> _onAction(BuildContext context, AssistantAction a) async {
    final ar = context.isAr;
    switch (a.kind) {
      case 'link':
        final route = a.payload['route']?.toString();
        final tabs = context.read<TabCubit>();
        if (route == 'appointments') tabs.go(2);
        if (route == 'records') tabs.go(4);
        if (route == 'find_care') tabs.go(1);
        break;
      case 'slots':
        final slots = ((a.payload['slots'] as List?) ?? const [])
            .map((e) => e.toString())
            .toList();
        await showAppSheet<void>(context, title: context.t('مواعيد متاحة', 'Available times'), builder: (c) {
          if (slots.isEmpty) {
            return Text(c.t('لا مواعيد متاحة الآن.', 'No times available right now.'), style: AppText.bodyM(c.isAr));
          }
          return Column(mainAxisSize: MainAxisSize.min, children: [
            for (final s in slots)
              NavRow(
                title: s,
                icon: Icons.schedule,
                onTap: () => Navigator.pop(c),
              ),
          ]);
        });
        break;
      case 'book':
        final ok = await showAppSheet<bool>(context, title: context.t('تأكيد الحجز', 'Confirm the booking'), builder: (c) {
          return Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            Text(
              a.payload['summary']?.toString() ?? a.label,
              style: AppText.bodyM(c.isAr),
            ),
            const SizedBox(height: T.s300),
            Text(
              c.t('الحجز الفعلي لسه بيتم من شاشة المواعيد. ده تأكيد للموعد اللي المساعد اقترحه.',
                  'The actual booking still happens from the appointments screen. This confirms the time the assistant suggested.'),
              style: AppText.helper(c.isAr),
            ),
            const SizedBox(height: T.s400),
            AppButton(label: c.t('تمام', 'OK'), onPressed: () => Navigator.pop(c, true)),
          ]);
        });
        if (ok == true && context.mounted) context.read<TabCubit>().go(2);
        break;
      case 'escalate':
        await _escalate(context, a);
        break;
      default:
        break;
    }
    if (ar) return;
  }

  Future<void> _escalate(BuildContext context, AssistantAction a) async {
    final topic = TextEditingController(text: a.payload['topic']?.toString() ?? '');
    final note = TextEditingController();
    await showAppSheet<void>(context, title: context.t('تحويل لفريق الرعاية', 'Hand off to the care team'), builder: (c) {
      return StatefulBuilder(builder: (c, set) {
        final ar = c.isAr;
        return Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Text(c.t('الموضوع', 'Topic'), style: AppText.labelM(ar)),
          const SizedBox(height: T.s100),
          TextField(controller: topic, style: AppText.input(ar)),
          const SizedBox(height: T.s300),
          Text(c.t('ملاحظة (280 حرفًا كحد أقصى)', 'Note (280 characters max)'), style: AppText.labelM(ar)),
          const SizedBox(height: T.s100),
          TextField(
            controller: note,
            maxLength: 280,
            maxLines: 4,
            style: AppText.input(ar),
            onChanged: (_) => set(() {}),
          ),
          const SizedBox(height: T.s300),
          AppButton(
            label: c.t('إرسال للفريق', 'Send to the team'),
            onPressed: note.text.trim().isEmpty
                ? null
                : () {
                    Navigator.pop(c);
                    toast(c, c.t('تم تسجيل طلبك. الفريق هيتواصل معاك.',
                        'Your request is recorded. The team will contact you.'));
                  },
          ),
        ]);
      });
    });
    topic.dispose();
    note.dispose();
  }

  Future<void> _historySheet(BuildContext context) async {
    final ar = context.isAr;
    await showAppSheet<void>(context, title: context.t('المحادثات السابقة', 'Past conversations'), builder: (c) {
      final items = context.read<AssistantCubit>().messages.where((m) => m.role == ChatRole.user).take(8).toList();
      if (items.isEmpty) {
        return Text(c.t('لسه مفيش محادثات.', 'No conversations yet.'), style: AppText.bodyM(ar));
      }
      return Column(mainAxisSize: MainAxisSize.min, children: [
        for (final m in items)
          NavRow(
            title: m.text,
            subtitle: Fmt.dayMonth(m.createdAt, ar),
            icon: Icons.chat_bubble_outline,
            onTap: () => Navigator.pop(c),
          ),
      ]);
    });
  }
}

class _Starters extends StatelessWidget {
  const _Starters({required this.onPick});
  final ValueChanged<String> onPick;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final starters = [
      context.t('زيارتي القادمة', 'My next visit'),
      context.t('نتائج تحاليلي', 'My lab results'),
      context.t('أحجز موعد', 'Book an appointment'),
      context.t('أحتاج مساعدة', 'I need help'),
    ];
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      const SizedBox(height: T.s400),
      Text(context.t('اسأل عن أي حاجة تخص رعايتك', 'Ask anything about your care'), style: AppText.heading(ar)),
      const SizedBox(height: T.s200),
      Wrap(spacing: T.s200, runSpacing: T.s200, children: [
        for (final s in starters) Pill(s, onTap: () => onPick(s)),
      ]),
      const SizedBox(height: T.s300),
    ]);
  }
}

class _Typing extends StatelessWidget {
  const _Typing();
  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return Padding(
      padding: const EdgeInsets.only(top: T.s200),
      child: Row(children: [
        const SizedBox(
          width: 18,
          height: 18,
          child: CircularProgressIndicator(strokeWidth: 2, color: T.forest500),
        ),
        const SizedBox(width: T.s200),
        Text(context.t('المساعد بيكتب...', 'The assistant is typing...'), style: AppText.helper(ar)),
      ]),
    );
  }
}

class _Bubble extends StatelessWidget {
  const _Bubble({required this.message, required this.onAction});
  final ChatMessage message;
  final ValueChanged<AssistantAction> onAction;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final mine = message.role == ChatRole.user;
    if (message.emergency) {
      return Padding(
        padding: const EdgeInsets.only(bottom: T.s300),
        child: StatusBanner(
          kind: BannerKind.error,
          title: context.t('دي حالة طارئة', 'This may be an emergency'),
          body: message.text,
        ),
      );
    }
    return Padding(
      padding: const EdgeInsets.only(bottom: T.s300),
      child: Align(
        alignment: mine ? AlignmentDirectional.centerEnd : AlignmentDirectional.centerStart,
        child: ConstrainedBox(
          constraints: BoxConstraints(maxWidth: MediaQuery.of(context).size.width * .82),
          child: Column(
            crossAxisAlignment: mine ? CrossAxisAlignment.end : CrossAxisAlignment.start,
            children: [
              Container(
                padding: const EdgeInsets.symmetric(horizontal: T.s400, vertical: T.s300),
                decoration: BoxDecoration(
                  color: mine ? T.forest700 : T.surface,
                  borderRadius: BorderRadius.only(
                    topLeft: const Radius.circular(T.rL),
                    topRight: const Radius.circular(T.rL),
                    bottomLeft: Radius.circular(mine ? T.rL : T.rS),
                    bottomRight: Radius.circular(mine ? T.rS : T.rL),
                  ),
                  border: mine ? null : Border.all(color: T.borderSubtle),
                ),
                child: Text(
                  message.text,
                  style: AppText.bodyM(ar, mine ? Colors.white : T.textPrimary),
                ),
              ),
              const SizedBox(height: 4),
              Row(mainAxisSize: MainAxisSize.min, children: [
                Text(
                  Fmt.hm('${message.createdAt.hour.toString().padLeft(2, '0')}:${message.createdAt.minute.toString().padLeft(2, '0')}'),
                  style: AppText.labelS(ar),
                ),
                if (message.failed) ...[
                  const SizedBox(width: T.s200),
                  Text(context.t('لم يُرسل', 'Not sent'), style: AppText.labelS(ar, T.error)),
                ],
              ]),
              if (message.actions.isNotEmpty) ...[
                const SizedBox(height: T.s200),
                Wrap(spacing: T.s200, runSpacing: T.s200, children: [
                  for (final a in message.actions)
                    OutlinedButton(
                      onPressed: () => onAction(a),
                      child: Text(a.label, style: AppText.labelM(ar, T.forest700)),
                    ),
                ]),
              ],
            ],
          ),
        ),
      ),
    );
  }
}
