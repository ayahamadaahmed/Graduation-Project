import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'core/prefs/app_settings_cubit.dart';
import 'core/theme/app_theme.dart';
import 'core/widgets/demo_ribbon.dart';
import 'features/auth/state/auth_bloc.dart';
import 'features/auth/state/auth_event.dart';
import 'features/auth/state/auth_state.dart';
import 'features/auth/UI/screens/sign_in_screen.dart';
import 'core/session/session_kind.dart';
import 'features/doctor/UI/screens/doctor_shell.dart';
import 'features/lab/UI/screens/lab_shell.dart';
import 'features/reception/UI/screens/reception_shell.dart';
import 'features/staff_auth/UI/screens/staff_access_denied_screen.dart';
import 'features/staff_auth/UI/screens/staff_sign_in_screen.dart';
import 'features/staff_auth/state/staff_auth_bloc.dart';
import 'features/staff_auth/state/staff_auth_event.dart';
import 'features/staff_auth/state/staff_auth_state.dart';
import 'features/shell/UI/screens/main_shell.dart';
import 'features/shell/state/tab_cubit.dart';
import 'features/discovery/data/discovery_repository.dart';
import 'features/discovery/state/search_cubit.dart';
import 'features/booking/state/appointments_cubit.dart';
import 'features/shell/UI/screens/offline_screen.dart';
import 'features/shell/UI/screens/server_error_screen.dart';
import 'features/shell/UI/screens/session_ended_screen.dart';
import 'features/shell/UI/screens/splash_screen.dart';
import 'features/shell/UI/screens/welcome_screen.dart';

final navigatorKey = GlobalKey<NavigatorState>();

class MedMindApp extends StatelessWidget {
  const MedMindApp({super.key});

  @override
  Widget build(BuildContext context) {
    final settings = context.watch<AppSettingsCubit>().state;
    return MaterialApp(
      navigatorKey: navigatorKey,
      title: 'MedMind',
      debugShowCheckedModeBanner: false,
      theme: buildTheme(settings.locale),
      locale: settings.locale,
      supportedLocales: const [Locale('ar'), Locale('en')],
      localizationsDelegates: const [
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      // Whenever either session changes state, drop every pushed screen so the
      // gate below decides what is visible.
      builder: (context, child) => MediaQuery(
        data: MediaQuery.of(context).copyWith(
            textScaler: TextScaler.linear(settings.textScale)),
        // Preview builds only: a strip above every screen. In a normal build
        // AppConfig.demoLogin is false and this is a pass-through.
        child: DemoRibbon(
          child: BlocListener<AuthBloc, AuthState>(
            listenWhen: (p, c) => p.status != c.status,
            listener: (_, __) =>
                navigatorKey.currentState?.popUntil((r) => r.isFirst),
            child: BlocListener<StaffAuthBloc, StaffAuthState>(
              listenWhen: (p, c) => p.status != c.status,
              listener: (_, __) =>
                  navigatorKey.currentState?.popUntil((r) => r.isFirst),
              child: child ?? const SizedBox.shrink(),
            ),
          ),
        ),
      ),
      home: const _Gate(),
    );
  }
}

/// Decides which app the person sees: the professional app (doctor, front desk
/// or lab, by role) when a staff session is active, otherwise the patient app.
class _Gate extends StatelessWidget {
  const _Gate();

  @override
  Widget build(BuildContext context) {
    final onboardingDone =
        context.watch<AppSettingsCubit>().state.onboardingDone;
    return BlocBuilder<StaffAuthBloc, StaffAuthState>(
      buildWhen: (p, c) => p.status != c.status,
      builder: (context, staff) {
        switch (staff.status) {
          case StaffAuthStatus.unknown:
            return const SplashScreen();
          case StaffAuthStatus.authenticated:
            // One professional app, three portals: the doctor, the front desk
            // and the laboratory. The provider admin stays on the web console.
            switch (StaffRole.portalFor(staff.role)) {
              case StaffRole.receptionApp:
                return const ReceptionShell();
              case StaffRole.labApp:
                return const LabShell();
              default:
                return const DoctorShell();
            }
          case StaffAuthStatus.denied:
            return const StaffAccessDeniedScreen();
          case StaffAuthStatus.sessionEnded:
            return SessionEndedScreen(onSignIn: () {
              context
                  .read<StaffAuthBloc>()
                  .add(const StaffDenialAcknowledged());
              navigatorKey.currentState?.push(MaterialPageRoute(
                  builder: (_) => const StaffSignInScreen()));
            });
          default:
            return _PatientGate(onboardingDone: onboardingDone);
        }
      },
    );
  }
}

class _PatientGate extends StatelessWidget {
  const _PatientGate({required this.onboardingDone});
  final bool onboardingDone;

  @override
  Widget build(BuildContext context) {
    return BlocBuilder<AuthBloc, AuthState>(
      buildWhen: (p, c) => p.status != c.status,
      builder: (context, state) {
        final bloc = context.read<AuthBloc>();
        switch (state.status) {
          case AuthStatus.unknown:
            return const SplashScreen();
          case AuthStatus.offline:
            return OfflineScreen(onRetry: () => bloc.add(const AuthStarted()));
          case AuthStatus.serverError:
            return ServerErrorScreen(
              requestId: bloc.state.error?.requestId,
              onRetry: () => bloc.add(const AuthStarted()),
            );
          case AuthStatus.sessionEnded:
            return SessionEndedScreen(
                onSignIn: () => bloc.add(const SessionEndedAcknowledged()));
          case AuthStatus.authenticated:
            return MultiBlocProvider(
              key: ValueKey(state.patient?.patientId),
              providers: [
                BlocProvider(create: (_) => TabCubit()),
                BlocProvider(create: (_) => AppointmentsCubit()),
                BlocProvider(
                    create: (c) => SearchCubit(c.read<DiscoveryRepository>())),
              ],
              child: const MainShell(),
            );
          case AuthStatus.unauthenticated:
            return onboardingDone ? const SignInScreen() : const WelcomeScreen();
        }
      },
    );
  }
}
