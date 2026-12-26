import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/network/api_exception.dart';
import '../../../../core/state/load_cubit.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/widgets/app_button.dart';
import '../../../../core/widgets/app_text_field.dart';
import '../../../../core/widgets/kit.dart';
import '../../../../core/widgets/status_banner.dart';
import '../../data/doctor_models.dart';
import '../../data/doctor_repository.dart';
import '../widgets/doctor_fields.dart';

/// D-15. Emergency access (break-glass): opens a time-limited access window
/// on a patient the doctor is not treating, with a reason that is reviewed.
class BreakGlassScreen extends StatefulWidget {
  const BreakGlassScreen({super.key, this.patientId});
  final String? patientId;
  @override
  State<BreakGlassScreen> createState() => _State();
}

class _State extends State<BreakGlassScreen> {
  late final _patient = TextEditingController(text: widget.patientId ?? '');
  final _reason = TextEditingController();
  String _code = 'life_threatening';
  BreakGlassInfo? _event;
  bool _busy = false;
  ApiException? _error;
  late final LoadCubit<List<BreakGlassInfo>> _reviews =
      LoadCubit<List<BreakGlassInfo>>(() async =>
          Result(await context.read<DoctorRepository>().breakGlassReviews()));

  @override
  void dispose() {
    _patient.dispose();
    _reason.dispose();
    _reviews.close();
    super.dispose();
  }

  Future<void> _start() async {
    if (_patient.text.trim().isEmpty || _reason.text.trim().isEmpty) {
      setState(() => _error = ApiException(
          code: 'LOCAL_REQUIRED',
          message: context.t('رقم المريض وسبب الوصول مطلوبان.',
              'The patient id and the reason are both required.')));
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final e = await context.read<DoctorRepository>().startBreakGlass(
            patientId: _patient.text.trim(),
            reasonCode: _code,
            reasonText: _reason.text.trim(),
          );
      if (!mounted) return;
      setState(() {
        _busy = false;
        _event = e;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _busy = false;
        _error = ApiException.from(e);
      });
    }
  }

  Future<void> _end() async {
    final e = _event;
    if (e == null) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final updated = await context.read<DoctorRepository>().endBreakGlass(e.id);
      if (!mounted) return;
      setState(() {
        _busy = false;
        _event = updated;
      });
    } catch (err) {
      if (!mounted) return;
      setState(() {
        _busy = false;
        _error = ApiException.from(err);
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final e = _event;
    return PageFrame(
      child: Column(children: [
        AppTopBar(title: context.t('وصول طارئ', 'Emergency access')),
        Expanded(
          child: ListView(padding: screenPad, children: [
            const SizedBox(height: T.s300),
            Text(
              context.t(
                  'يفتح وصول طارئ نافذة مؤقتة لملف مريض لا تعالجه، ويُسجَّل السبب للمراجعة. استخدمه فقط في الحالات الحرجة.',
                  'Break-glass opens a temporary window on a patient you are not treating, and the reason is reviewed. Use it only in a real emergency.'),
              style: AppText.bodyS(ar),
            ),
            const SizedBox(height: T.s400),
            if (_error != null) ...[
              StatusBanner(
                kind: BannerKind.warning,
                title: _error!.code == 'NETWORK'
                    ? context.t('تعذّر الوصول إلى الخادم.', 'Cannot reach the server.')
                    : _error!.message,
              ),
              const SizedBox(height: T.s400),
            ],
            if (e == null) ...[
              AppTextField(
                controller: _patient,
                label: context.t('رقم المريض', 'Patient id'),
                mono: true,
              ),
              const SizedBox(height: T.s400),
              DoctorChoice<String>(
                label: context.t('السبب', 'Reason'),
                values: const [
                  'life_threatening',
                  'unconscious_patient',
                  'urgent_treatment',
                  'other_emergency',
                ],
                labels: [
                  context.t('خطر على الحياة', 'Life threatening'),
                  context.t('مريض فاقد الوعي', 'Unconscious patient'),
                  context.t('علاج عاجل', 'Urgent treatment'),
                  context.t('طارئ آخر', 'Other emergency'),
                ],
                selected: _code,
                onChanged: (v) => setState(() => _code = v),
              ),
              const SizedBox(height: T.s400),
              DoctorTextArea(
                controller: _reason,
                label: context.t('تفاصيل السبب', 'Reason detail'),
                helper: context.t('حتى ٥٠٠ حرف.', 'Up to 500 characters.'),
                minLines: 3,
              ),
              const SizedBox(height: T.s400),
              AppButton(
                label: context.t('بدء الوصول الطارئ', 'Start emergency access'),
                loading: _busy,
                onPressed: _busy ? null : _start,
              ),
            ] else ...[
              AppCard(
                child: Column(children: [
                  Row(children: [
                    Expanded(
                        child: Text(
                            e.isActive
                                ? context.t('الوصول مفتوح', 'Access open')
                                : context.t('الوصول مغلق', 'Access closed'),
                            style: AppText.heading(ar))),
                    StatusPill(
                      e.reviewStatus,
                      tone: e.reviewStatus == 'pending' ? Tone.warning : Tone.success,
                    ),
                  ]),
                  const SizedBox(height: T.s200),
                  KvRow(context.t('السبب', 'Reason'), e.reasonCode),
                  KvRow(context.t('البداية', 'Started'), e.startedAt),
                  KvRow(context.t('ينتهي', 'Expires'), e.expiresAt),
                  if (e.endedAt != null) KvRow(context.t('أُغلق', 'Ended'), e.endedAt),
                ]),
              ),
              const SizedBox(height: T.s300),
              if (e.isActive)
                AppButton(
                  label: context.t('إنهاء الوصول الآن', 'End access now'),
                  kind: AppButtonKind.destructive,
                  loading: _busy,
                  onPressed: _busy ? null : _end,
                ),
            ],
            const SizedBox(height: T.s600),
            SectionTitle(context.t('مراجعات معلّقة', 'Pending reviews')),
            const SizedBox(height: T.s200),
            BlocProvider.value(
              value: _reviews,
              child: BlocBuilder<LoadCubit<List<BreakGlassInfo>>, Load<List<BreakGlassInfo>>>(
                builder: (context, load) => LoadView<List<BreakGlassInfo>>(
                  load: load,
                  onRetry: () => _reviews.load(),
                  builder: (context, items) => items.isEmpty
                      ? Text(context.t('لا مراجعات معلّقة.', 'Nothing pending.'),
                          style: AppText.helper(ar))
                      : Column(children: [
                          for (final r in items)
                            Padding(
                              padding: const EdgeInsets.only(bottom: T.s200),
                              child: AppCard(
                                padding: const EdgeInsets.all(T.s300),
                                child: Column(
                                    crossAxisAlignment: CrossAxisAlignment.start,
                                    children: [
                                      Text(r.patientId ?? r.id, style: AppText.bodyM(ar)),
                                      Text('${r.reasonCode} · ${r.startedAt}',
                                          style: AppText.helper(ar)),
                                    ]),
                              ),
                            ),
                        ]),
                ),
              ),
            ),
            const SizedBox(height: T.s600),
          ]),
        ),
      ]),
    );
  }
}
