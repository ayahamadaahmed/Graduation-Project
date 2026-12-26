import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'package:permission_handler/permission_handler.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/util/fmt.dart';
import '../../../../core/widgets/app_button.dart';
import '../../../../core/widgets/kit.dart';
import '../../../../core/widgets/status_banner.dart';
import '../../data/teleconsult_models.dart';
import '../../data/teleconsult_repository.dart';
import '../../state/teleconsult_cubit.dart';
import 'call_screen.dart';

/// The room before the room: permissions, the facts, and the recording
/// consent. Joining stays disabled until both the consent (patient) and the
/// room token from our backend are settled.
class WaitingRoomScreen extends StatefulWidget {
  const WaitingRoomScreen({super.key, required this.visit, required this.isDoctor});

  final TeleconsultVisit visit;
  final bool isDoctor;

  @override
  State<WaitingRoomScreen> createState() => _State();
}

class _State extends State<WaitingRoomScreen> {
  bool _asking = true;
  bool _denied = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) => _askPermissions());
  }

  Future<void> _askPermissions() async {
    // The web build has no permission_handler channel; the browser asks on
    // join instead.
    if (kIsWeb) {
      setState(() => _asking = false);
      return;
    }
    try {
      final statuses = await [Permission.camera, Permission.microphone].request();
      final denied = statuses.values.any((s) => !s.isGranted);
      if (!mounted) return;
      setState(() {
        _denied = denied;
        _asking = false;
      });
    } catch (_) {
      if (!mounted) return;
      setState(() => _asking = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final v = widget.visit;
    return BlocProvider(
      create: (_) => TeleconsultCubit(
        context.read<TeleconsultRepository>(),
        appointmentId: v.appointmentId,
        isDoctor: widget.isDoctor,
      )..prepare(),
      child: Builder(builder: (context) {
        final state = context.watch<TeleconsultCubit>().state;
        final cubit = context.read<TeleconsultCubit>();
        final ready = state is TeleconsultReady;
        return PageFrame(
          bottom: AppButton(
            icon: Icons.video_call_outlined,
            label: state is TeleconsultLoading
                ? context.t('جارٍ التحقق من الغرفة...', 'Checking the room...')
                : context.t('دخول الغرفة', 'Join the room'),
            loading: state is TeleconsultLoading,
            onPressed: ready && !_denied && !_asking
                ? () => pushFull(
                      context,
                      CallScreen(
                        access: (state).access,
                        counterpart: v.counterpart,
                        encounterNo: v.appointmentId,
                        isDoctor: widget.isDoctor,
                        onEndVisit: () => cubit.endVisit(0),
                      ),
                    )
                : null,
          ),
          child: ListView(padding: screenPad, children: [
            AppTopBar(
              title: context.t('غرفة الانتظار', 'Waiting room'),
              subtitle: v.counterpart,
            ),
            const SizedBox(height: T.s300),
            AppCard(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Row(children: [
                  const IconTile(Icons.videocam_outlined),
                  const SizedBox(width: T.s300),
                  Expanded(
                    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      Text(v.counterpart, style: AppText.heading(ar)),
                      Text('${v.branch(ar)} · ${Fmt.dayLong(v.date, ar)} · ${v.start}',
                          style: AppText.helper(ar)),
                    ]),
                  ),
                ]),
                if (v.reason(ar).isNotEmpty) ...[
                  const SizedBox(height: T.s300),
                  KvRow(context.t('سبب الزيارة', 'Reason'), v.reason(ar)),
                ],
                KvRow(context.t('رقم الزيارة', 'Visit number'), v.appointmentId, mono: true),
              ]),
            ),
            const SizedBox(height: T.s300),
            if (_asking)
              const SkeletonList(count: 1)
            else if (_denied)
              StatusBanner(
                kind: BannerKind.warning,
                title: context.t('لن تعمل المكالمة بدون الكاميرا والميكروفون',
                    "The call can't work without the camera and microphone"),
                body: context.t(
                  'افتح إعدادات المتصفح أو الهاتف واسمح بالكاميرا والميكروفون لـ MedMind، ثم حاول مرة أخرى.',
                  'Allow camera and microphone for MedMind in your browser or phone settings, then try again.',
                ),
              ),
            if (_denied) ...[
              const SizedBox(height: T.s200),
              AppButton(
                kind: AppButtonKind.secondary,
                label: context.t('إعادة طلب الإذن', 'Ask again'),
                onPressed: _askPermissions,
              ),
            ],
            const SizedBox(height: T.s300),
            _ConsentCard(visit: v, isDoctor: widget.isDoctor),
            const SizedBox(height: T.s300),
            _RoomState(state: state, isDoctor: widget.isDoctor, onRetry: cubit.retry),
            const SizedBox(height: T.s800),
          ]),
        );
      }),
    );
  }
}

class _ConsentCard extends StatelessWidget {
  const _ConsentCard({required this.visit, required this.isDoctor});

  final TeleconsultVisit visit;
  final bool isDoctor;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final state = context.watch<TeleconsultCubit>().state;
    final cubit = context.read<TeleconsultCubit>();
    final consent = state is TeleconsultNeedsConsent ? state.status : cubit.consent;
    final saving = state is TeleconsultNeedsConsent && state.saving;
    final accepted = consent == ConsentStatus.accepted;
    final declined = consent == ConsentStatus.declined;

    if (isDoctor) {
      return AppCard(
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(context.t('موافقة المريض على التسجيل', "The patient's recording consent"),
              style: AppText.heading(ar)),
          const SizedBox(height: T.s200),
          Row(children: [
            StatusPill(
              accepted
                  ? context.t('موافق على التسجيل', 'Recording accepted')
                  : declined
                      ? context.t('رفض التسجيل', 'Recording declined')
                      : context.t('لم يقرر بعد', 'Not decided yet'),
              tone: accepted
                  ? Tone.success
                  : declined
                      ? Tone.error
                      : Tone.neutral,
              icon: accepted ? Icons.check : null,
            ),
          ]),
          const SizedBox(height: T.s200),
          Text(
            context.t(
              'الموافقة يمنحها المريض بنفسه. لا يمكنك تغييرها من هنا.',
              'The patient gives this consent themselves. You cannot change it here.',
            ),
            style: AppText.bodyS(ar),
          ),
        ]),
      );
    }

    return AppCard(
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text(context.t('تسجيل الاستشارة', 'Recording the consultation'),
            style: AppText.heading(ar)),
        const SizedBox(height: T.s200),
        Text(
          context.t(
            'نسجّل الصوت والصورة لهذه الاستشارة لمراجعة الطبيب وتوثيق الزيارة. التسجيل يُحفظ في ملفك الطبي، ويمكنك طلب حذفه لاحقًا من مكتب الاستقبال.',
            'We record the audio and video of this consultation so your doctor can review it and the visit can be documented. The recording is kept in your medical record, and you can ask the front desk to delete it later.',
          ),
          style: AppText.bodyS(ar),
        ),
        const SizedBox(height: T.s300),
        InkWell(
          borderRadius: BorderRadius.circular(T.rM),
          onTap: saving
              ? null
              : () => cubit.answerConsent(!accepted),
          child: Row(children: [
            Checkbox(
              value: accepted,
              onChanged: saving ? null : (v) => cubit.answerConsent(v ?? false),
            ),
            Expanded(
              child: Text(context.t('أمنح موافقتي لتسجيل الاستشارة', 'I agree to the consultation being recorded'),
                  style: AppText.labelM(ar)),
            ),
          ]),
        ),
        if (declined) ...[
          const SizedBox(height: T.s200),
          StatusBanner(
            kind: BannerKind.warning,
            title: context.t('لن تبدأ الزيارة بدون موافقتك', "The visit won't start without your consent"),
            body: context.t(
              'يمكنك إعادة الموافقة في أي وقت من هذه الشاشة، أو تأجيل الزيارة إلى موعد آخر.',
              'You can agree at any time from this screen, or move the visit to another time.',
            ),
          ),
        ],
        if (saving) ...[
          const SizedBox(height: T.s200),
          Text(context.t('جارٍ حفظ اختيارك...', 'Saving your choice...'), style: AppText.helper(ar)),
        ],
      ]),
    );
  }
}

class _RoomState extends StatelessWidget {
  const _RoomState({required this.state, required this.isDoctor, required this.onRetry});

  final TeleconsultState state;
  final bool isDoctor;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    if (state is TeleconsultUnavailable) {
      final reason = (state as TeleconsultUnavailable).reason;
      final notConfirmed = reason == 'video-not-confirmed';
      return StatusBanner(
        kind: BannerKind.info,
        title: notConfirmed
            ? context.t('الزيارة غير مؤكَّدة بعد', 'This visit is not confirmed yet')
            : context.t('المكالمة المرئية غير مُفعّلة على السيرفر بعد',
                'Video calling is not enabled on the server yet'),
        body: notConfirmed
            ? context.t(
                'لا تُفتح الغرفة إلا لزيارة مؤكَّدة من نوع استشارة عن بُعد. اطلب من مكتب الاستقبال تأكيد الموعد.',
                'A room only opens for a confirmed online consultation. Ask the front desk to confirm the appointment.',
              )
            : context.t(
                'التطبيق جاهز، لكن خدمة المكالمات لم تُربط بعد. لن نفتح غرفة وهمية.',
                'The app is ready, but the calling service is not connected yet. We will not open a fake room.',
              ),
      );
    }
    if (state is TeleconsultError) {
      return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        StatusBanner(
          kind: BannerKind.error,
          title: context.t('تعذّر تجهيز الغرفة', "We couldn't prepare the room"),
          body: (state as TeleconsultError).error.message,
        ),
        const SizedBox(height: T.s200),
        AppButton(
          kind: AppButtonKind.secondary,
          label: context.t('إعادة المحاولة', 'Try again'),
          onPressed: onRetry,
        ),
      ]);
    }
    if (state is TeleconsultReady) {
      return Row(children: [
        const Icon(Icons.check_circle_outline, color: T.success, size: 20),
        const SizedBox(width: T.s200),
        Expanded(
          child: Text(
            context.t('الغرفة جاهزة. اضغط «دخول الغرفة» للبدء.',
                'The room is ready. Tap "Join the room" to start.'),
            style: AppText.bodyS(ar),
          ),
        ),
      ]);
    }
    return const SizedBox.shrink();
  }
}
