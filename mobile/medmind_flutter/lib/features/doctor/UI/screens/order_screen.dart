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
import '../widgets/doctor_kit.dart';

/// D-11. Order a lab test or radiology service, then refer it to a partner
/// provider. A service request is the order; the referral carries it out.
class OrderScreen extends StatefulWidget {
  const OrderScreen({super.key, required this.patient});
  final PatientRef patient;
  @override
  State<OrderScreen> createState() => _State();
}

class _State extends State<OrderScreen> {
  late final LoadCubit<List<CatalogItem>> _catalog =
      LoadCubit<List<CatalogItem>>(() async =>
          Result(await context.read<DoctorRepository>().serviceCatalog()));
  final _encounter = TextEditingController();
  final _question = TextEditingController();
  final _destination = TextEditingController();
  CatalogItem? _picked;
  String _priority = 'routine';
  String? _requestId;
  ReferralItem? _referral;
  bool _busy = false;
  ApiException? _error;

  @override
  void dispose() {
    _catalog.close();
    _encounter.dispose();
    _question.dispose();
    _destination.dispose();
    super.dispose();
  }

  Future<void> _order() async {
    final item = _picked;
    final encounter = _encounter.text.trim();
    if (item == null || encounter.isEmpty) {
      setState(() => _error = ApiException(
          code: 'LOCAL_REQUIRED',
          message: context.t('اختر خدمة وأدخل رقم الزيارة.',
              'Pick a service and enter the encounter id.')));
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final r = await context.read<DoctorRepository>().createServiceRequest(
            patientId: widget.patient.id,
            encounterId: encounter,
            serviceCode: item.code,
            priority: _priority,
            clinicalQuestion: _question.text,
          );
      if (!mounted) return;
      setState(() {
        _busy = false;
        _requestId = r['id']?.toString();
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _busy = false;
        _error = ApiException.from(e);
      });
    }
  }

  Future<void> _refer() async {
    final requestId = _requestId;
    if (requestId == null || _destination.text.trim().isEmpty) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final r = await context.read<DoctorRepository>().createReferral(
            serviceRequestId: requestId,
            destinationProviderId: _destination.text,
          );
      if (!mounted) return;
      setState(() {
        _busy = false;
        _referral = r;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _busy = false;
        _error = ApiException.from(e);
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return PageFrame(
      child: Column(children: [
        AppTopBar(title: context.t('طلب تحليل أو إحالة', 'Order a test or refer')),
        Expanded(
          child: ListView(padding: screenPad, children: [
            const SizedBox(height: T.s300),
            Text(widget.patient.name, style: AppText.titleSection(ar)),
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
            AppTextField(
              controller: _encounter,
              label: context.t('رقم الزيارة (Encounter)', 'Encounter id'),
              helper: context.t('الطلب يُسجَّل داخل زيارة.',
                  'An order is recorded inside an encounter.'),
              mono: true,
            ),
            const SizedBox(height: T.s400),
            SectionTitle(context.t('الخدمة', 'Service')),
            const SizedBox(height: T.s200),
            BlocProvider.value(
              value: _catalog,
              child: BlocBuilder<LoadCubit<List<CatalogItem>>, Load<List<CatalogItem>>>(
                builder: (context, load) => LoadView<List<CatalogItem>>(
                  load: load,
                  onRetry: () => _catalog.load(),
                  builder: (context, items) => items.isEmpty
                      ? Text(
                          context.t('لا خدمات في كتالوج مقدم الخدمة.',
                              'The provider catalog is empty.'),
                          style: AppText.helper(ar))
                      : Column(children: [
                          for (final item in items.take(40))
                            Padding(
                              padding: const EdgeInsets.only(bottom: T.s200),
                              child: AppCard(
                                onTap: () => setState(() => _picked = item),
                                color: _picked?.code == item.code
                                    ? T.lime150
                                    : T.surface,
                                padding: const EdgeInsets.all(T.s300),
                                child: Row(children: [
                                  Icon(
                                      _picked?.code == item.code
                                          ? Icons.radio_button_checked
                                          : Icons.radio_button_unchecked,
                                      size: 20,
                                      color: T.forest700),
                                  const SizedBox(width: T.s300),
                                  Expanded(
                                    child: Column(
                                        crossAxisAlignment: CrossAxisAlignment.start,
                                        children: [
                                          Text(item.name(ar), style: AppText.bodyM(ar)),
                                          Text(
                                              [item.category, item.modality]
                                                  .whereType<String>()
                                                  .where((e) => e.isNotEmpty)
                                                  .join(' · '),
                                              style: AppText.helper(ar)),
                                        ]),
                                  ),
                                ]),
                              ),
                            ),
                        ]),
                ),
              ),
            ),
            const SizedBox(height: T.s400),
            DoctorChoice<String>(
              label: context.t('الأولوية', 'Priority'),
              values: const ['routine', 'urgent', 'stat'],
              labels: [
                context.t('عادي', 'Routine'),
                context.t('عاجل', 'Urgent'),
                context.t('فوري', 'STAT'),
              ],
              selected: _priority,
              onChanged: (v) => setState(() => _priority = v),
            ),
            const SizedBox(height: T.s400),
            DoctorTextArea(
              controller: _question,
              label: context.t('السؤال السريري', 'Clinical question'),
              minLines: 3,
            ),
            const SizedBox(height: T.s400),
            AppButton(
              label: context.t('إنشاء الطلب', 'Create order'),
              loading: _busy,
              onPressed: _busy || _requestId != null ? null : _order,
            ),
            if (_requestId != null) ...[
              const SizedBox(height: T.s500),
              StatusBanner(
                kind: BannerKind.success,
                title: context.t('تم إنشاء الطلب', 'Order created'),
                body: _requestId,
              ),
              const SizedBox(height: T.s400),
              SectionTitle(context.t('إحالة إلى جهة خارجية', 'Refer to a partner')),
              const SizedBox(height: T.s200),
              AppTextField(
                controller: _destination,
                label: context.t('معرّف مقدم الخدمة المستقبِل',
                    'Destination provider id'),
                helper: context.t('من كتالوج الشركاء أو من فريق الباك إند.',
                    'From the partner list, or ask the backend team.'),
                mono: true,
              ),
              const SizedBox(height: T.s300),
              AppButton(
                label: context.t('إنشاء الإحالة', 'Create referral'),
                kind: AppButtonKind.secondary,
                loading: _busy,
                onPressed: _busy || _referral != null ? null : _refer,
              ),
            ],
            if (_referral != null) ...[
              const SizedBox(height: T.s400),
              AppCard(
                child: Column(children: [
                  Row(children: [
                    Expanded(
                        child: Text(context.t('الإحالة', 'Referral'),
                            style: AppText.heading(ar))),
                    doctorStatusPill(context, _referral!.status),
                  ]),
                  const SizedBox(height: T.s200),
                  KvRow(context.t('رقم الإحالة', 'Referral'), _referral!.id, mono: true),
                  if (_referral!.authorizationReference != null)
                    KvRow(context.t('رقم التصريح', 'Authorisation'),
                        _referral!.authorizationReference, mono: true),
                ]),
              ),
            ],
            const SizedBox(height: T.s600),
          ]),
        ),
      ]),
    );
  }
}
