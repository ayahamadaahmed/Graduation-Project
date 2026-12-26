import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'package:flutter_localizations/flutter_localizations.dart';

import '../lib/core/network/api_client.dart';
import '../lib/core/storage/token_storage.dart';
import '../lib/core/theme/app_theme.dart';
import '../lib/features/ai_reports/UI/screens/ai_report_detail_screen.dart';
import '../lib/features/ai_reports/UI/screens/ai_reports_list_screen.dart';
import '../lib/features/ai_reports/data/ai_report_models.dart';
import '../lib/features/ai_reports/data/ai_report_repository.dart';
import '../lib/features/assistant/data/assistant_gateway.dart';
import '../lib/features/assistant/state/assistant_cubit.dart';
import '../lib/features/assistant/UI/screens/assistant_screen.dart';
import '../lib/features/booking/state/appointments_cubit.dart';
import '../lib/features/shell/state/tab_cubit.dart';
import '../lib/features/teleconsult/UI/screens/teleconsult_hub_screen.dart';
import '../lib/features/teleconsult/UI/screens/waiting_room_screen.dart';
import '../lib/features/teleconsult/data/teleconsult_models.dart';
import '../lib/features/teleconsult/data/teleconsult_repository.dart';

/// Screenshot harness: boots ONE new screen at a time so the screens can be
/// captured from the real widget tree without walking the sign-in flow.
/// Not part of the shipped app; run it with
///   flutter build web -t tool/screenshot_main.dart
/// and open #assistant, #teleconsult, #waiting, #notes or #note-detail.
void main() {
  final target = Uri.base.fragment;
  final api = ApiClient(tokens: TokenStorage());
  final locale = const Locale('ar');
  runApp(
    MultiRepositoryProvider(
      providers: [
        RepositoryProvider.value(value: api),
        RepositoryProvider(create: (_) => TeleconsultRepository(api)),
        RepositoryProvider(create: (_) => AiReportRepository(api)),
      ],
      child: MultiBlocProvider(
        providers: [
          BlocProvider(create: (_) => TabCubit()),
          BlocProvider(create: (_) => AppointmentsCubit()),
          BlocProvider(create: (_) => AssistantCubit(assistantGateway())),
        ],
        child: MaterialApp(
          debugShowCheckedModeBanner: false,
          theme: buildTheme(locale),
          locale: locale,
          supportedLocales: const [Locale('ar'), Locale('en')],
          localizationsDelegates: const [
            GlobalMaterialLocalizations.delegate,
            GlobalWidgetsLocalizations.delegate,
            GlobalCupertinoLocalizations.delegate,
          ],
          home: _screenFor(target),
        ),
      ),
    ),
  );
}

Widget _screenFor(String target) {
  switch (target) {
    case 'teleconsult':
      return const TeleconsultHubScreen();
    case 'waiting':
      return WaitingRoomScreen(
        isDoctor: false,
        visit: TeleconsultVisit(
          appointmentId: 'demo-online-1',
          counterpart: 'د. هالة منصور',
          date: DateTime.now(),
          start: '18:30',
          branchAr: 'عيادة فيكتيفا — المهندسين',
          branchEn: 'Victiva Clinic — Mohandessin',
          reasonAr: 'متابعة ضغط الدم',
          reasonEn: 'Blood pressure follow-up',
        ),
      );
    case 'notes':
      return const AiReportsListScreen();
    case 'note-detail':
      return const AiReportDetailScreen(
        id: 'demo-ai-1',
        seed: AiReport(
          id: 'demo-ai-1',
          encounterId: 'ENC-2041',
          patientId: 'demo-p1',
          patientName: 'منى عبد الرحمن',
          status: AiReportStatus.draft,
          confidence: .82,
          modelVersion: 'notes-0.4',
          warnings: ['لم تُسجَّل حساسية دوائية في هذا اللقاء.'],
          soap: Soap(
            subjective: 'صداع متكرر من أسبوعين، يزيد آخر النهار.',
            objective: 'ضغط 130/85، نبض 78، حرارة 36.8.',
            assessment: 'صداع توتري محتمل.',
            plan: 'مسكّن عند اللزوم، متابعة بعد أسبوعين.',
          ),
        ),
      );
    default:
      return const AssistantScreen();
  }
}
