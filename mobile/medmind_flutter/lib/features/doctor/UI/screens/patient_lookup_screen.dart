import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/network/api_exception.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/widgets/app_button.dart';
import '../../../../core/widgets/app_text_field.dart';
import '../../../../core/widgets/kit.dart';
import '../../../../core/widgets/status_banner.dart';
import '../../data/doctor_models.dart';
import '../../data/doctor_repository.dart';
import '../widgets/doctor_kit.dart';
import 'chart_screen.dart';

/// D-03. Two ways in: the provider directory (name, phone or patient code)
/// and the national-ID lookup that the front desk uses.
class PatientLookupScreen extends StatefulWidget {
  const PatientLookupScreen({super.key});
  @override
  State<PatientLookupScreen> createState() => _State();
}

class _State extends State<PatientLookupScreen> {
  final _query = TextEditingController();
  final _nid = TextEditingController();
  int _mode = 0;
  bool _busy = false;
  ApiException? _error;
  List<PatientRef> _results = const [];
  bool _searched = false;

  @override
  void dispose() {
    _query.dispose();
    _nid.dispose();
    super.dispose();
  }

  Future<void> _search() async {
    final repo = context.read<DoctorRepository>();
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      if (_mode == 0) {
        final q = _query.text.trim();
        if (q.isEmpty) {
          setState(() => _busy = false);
          return;
        }
        final r = await repo.searchPatients(q);
        if (!mounted) return;
        setState(() {
          _results = r;
          _searched = true;
          _busy = false;
        });
      } else {
        final nid = _nid.text.trim();
        if (nid.length != 14) {
          setState(() {
            _busy = false;
            _error = ApiException(
                code: 'LOCAL_NID',
                message: context.t('الرقم القومي ١٤ رقمًا.',
                    'The national ID is 14 digits.'));
          });
          return;
        }
        final p = await repo.lookupByNationalId(nid, arabic: context.isAr);
        if (!mounted) return;
        setState(() {
          _results = p == null ? const [] : [p];
          _searched = true;
          _busy = false;
        });
      }
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _busy = false;
        _error = ApiException.from(e);
      });
    }
  }

  void _open(PatientRef p) => pushIn(context, ChartScreen(patient: p));

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return PageFrame(
      child: ListView(padding: screenPad, children: [
        Padding(
          padding: const EdgeInsets.only(top: T.s400, bottom: T.s300),
          child: Text(context.t('المرضى', 'Patients'), style: AppText.titlePage(ar)),
        ),
        SegmentTabs(
          labels: [
            context.t('بالاسم أو الهاتف', 'Name or phone'),
            context.t('بالرقم القومي', 'National ID'),
          ],
          index: _mode,
          onChanged: (i) => setState(() {
            _mode = i;
            _results = const [];
            _searched = false;
            _error = null;
          }),
        ),
        const SizedBox(height: T.s400),
        if (_mode == 0)
          AppTextField(
            controller: _query,
            label: context.t('ابحث في مرضى مقدم الخدمة', 'Search this provider’s patients'),
            helper: context.t('الاسم أو الهاتف أو كود المريض.',
                'Name, phone or patient code.'),
            textInputAction: TextInputAction.search,
            onSubmitted: _search,
          )
        else
          AppTextField(
            controller: _nid,
            label: context.t('الرقم القومي', 'National ID'),
            helper: context.t('١٤ رقمًا، كما في ملف المريض.',
                '14 digits, as on the patient record.'),
            mono: true,
            digitsOnly: true,
            maxLength: 14,
            textInputAction: TextInputAction.search,
            onSubmitted: _search,
          ),
        const SizedBox(height: T.s300),
        AppButton(
          label: context.t('بحث', 'Search'),
          loading: _busy,
          onPressed: _busy ? null : _search,
        ),
        const SizedBox(height: T.s600),
        if (_error != null) ...[
          StatusBanner(
            kind: _error!.code == 'LOCAL_NID' ? BannerKind.info : BannerKind.warning,
            title: _error!.code == 'NETWORK'
                ? context.t('تعذّر الوصول إلى الخادم.', 'Cannot reach the server.')
                : _error!.message,
          ),
          const SizedBox(height: T.s400),
        ],
        if (_searched && _results.isEmpty && _error == null)
          EmptyState(
            icon: Icons.person_search_outlined,
            title: context.t('لا نتائج', 'No match'),
            body: _mode == 0
                ? context.t('جرّب الهاتف أو كود المريض.',
                    'Try the phone number or the patient code.')
                : context.t(
                    'الرقم القومي غير مسجّل عند مقدم الخدمة. التسجيل يتم في مكتب الاستقبال.',
                    'That national ID is not registered with this provider. Registration happens at the front desk.'),
          ),
        for (final p in _results)
          Padding(
            padding: const EdgeInsets.only(bottom: T.s300),
            child: PatientCard(
                patient: p,
                onTap: () => _open(p),
                trailing: const Icon(Icons.chevron_right, color: T.textTertiary)),
          ),
      ]),
    );
  }
}
