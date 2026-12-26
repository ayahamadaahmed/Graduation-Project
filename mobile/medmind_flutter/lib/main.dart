import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'app.dart';
import 'core/network/api_client.dart';
import 'core/prefs/app_settings_cubit.dart';
import 'core/storage/token_storage.dart';
import 'features/auth/data/auth_remote_data_source.dart';
import 'features/auth/data/auth_repository.dart';
import 'features/auth/state/auth_bloc.dart';
import 'features/auth/state/auth_event.dart';
import 'features/account/data/account_repository.dart';
import 'features/discovery/data/discovery_repository.dart';
import 'features/records/data/records_repository.dart';
import 'features/staff_auth/data/staff_auth_remote_data_source.dart';
import 'features/staff_auth/data/staff_auth_repository.dart';
import 'features/staff_auth/state/staff_auth_bloc.dart';
import 'features/staff_auth/state/staff_auth_event.dart';
import 'features/doctor/data/doctor_repository.dart';
import 'features/lab/data/lab_repository.dart';
import 'features/reception/data/reception_repository.dart';
import 'features/teleconsult/data/teleconsult_repository.dart';
import 'features/ai_reports/data/ai_report_repository.dart';
import 'features/assistant/data/assistant_gateway.dart';
import 'features/assistant/state/assistant_cubit.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  final prefs = await SharedPreferences.getInstance();

  // Manual wiring; swap for get_it later if the app grows.
  final tokens = TokenStorage();
  final api = ApiClient(tokens: tokens);
  final repo = AuthRepository(AuthRemoteDataSource(api), tokens);
  final staffRepo =
      StaffAuthRepository(StaffAuthRemoteDataSource(api), tokens);

  runApp(
    MultiBlocProvider(
      providers: [
        RepositoryProvider.value(value: repo),
        RepositoryProvider(create: (_) => DiscoveryRepository(api)),
        RepositoryProvider(create: (_) => RecordsRepository(api)),
        RepositoryProvider(create: (_) => AccountRepository(api)),
        RepositoryProvider(create: (_) => DoctorRepository(api)),
        RepositoryProvider(create: (_) => ReceptionRepository()),
        RepositoryProvider(create: (_) => LabRepository()),
        RepositoryProvider(create: (_) => TeleconsultRepository(api)),
        RepositoryProvider(create: (_) => AiReportRepository(api)),
        BlocProvider(create: (_) => AssistantCubit(assistantGateway())),
        BlocProvider(create: (_) => AppSettingsCubit(prefs)),
        BlocProvider(
          create: (_) => AuthBloc(repo, sessionExpired: api.onSessionExpired)
            ..add(const AuthStarted()),
        ),
        BlocProvider(
          create: (_) =>
              StaffAuthBloc(staffRepo, sessionExpired: api.onSessionExpired)
                ..add(const StaffAuthStarted()),
        ),
      ],
      child: const MedMindApp(),
    ),
  );
}
