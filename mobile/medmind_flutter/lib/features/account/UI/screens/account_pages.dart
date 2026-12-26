import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/state/load_cubit.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/util/fmt.dart';
import '../../../../core/widgets/app_button.dart';
import '../../../../core/widgets/app_text_field.dart';
import '../../../../core/widgets/otp_input.dart';
import '../../../../core/widgets/status_banner.dart';
import '../../../../core/widgets/kit.dart';
import '../../../auth/state/auth_bloc.dart';
import '../../../discovery/data/discovery_models.dart';
import '../../../discovery/data/discovery_repository.dart';
import '../../data/account_models.dart';
import '../../data/account_repository.dart';

typedef _L<X> = LoadCubit<List<X>>;

/// Shared scaffold: top bar + loaded list body + optional bottom action.
class _ListPage<X> extends StatelessWidget {
  const _ListPage({required this.title, required this.loader, required this.builder, this.bottom, this.intro});
  final String title;
  final Future<List<X>> Function(AccountRepository) loader;
  final Widget Function(BuildContext, List<X>, Future<void> Function()) builder;
  final Widget Function(BuildContext, Future<void> Function())? bottom;
  final Widget? intro;
  @override
  Widget build(BuildContext context) => BlocProvider(
        create: (c) => _L<X>(() async => Result(await loader(c.read<AccountRepository>()))),
        child: Builder(builder: (context) {
          final cubit = context.read<_L<X>>();
          Future<void> reload() => cubit.load(silent: true);
          return PageFrame(
            bottom: bottom == null ? null : BottomBar(child: bottom!(context, reload)),
            child: Column(children: [
              AppTopBar(title: title),
              Expanded(child: ListView(padding: screenPad, children: [
                if (intro != null) Padding(padding: const EdgeInsets.only(bottom: T.s300), child: intro),
                LoadView<List<X>>(load: context.watch<_L<X>>().state, onRetry: cubit.load, builder: (c, l) => builder(c, l, reload)),
                const SizedBox(height: T.s800),
              ])),
            ]),
          );
        }),
      );
}

Future<void> _guard(BuildContext c, Future<void> Function() f) async {
  try {
    await f();
  } catch (_) {
    if (c.mounted) toast(c, c.t('تعذّر إتمام العملية. حاول مرة أخرى.', "Couldn't complete that. Try again."));
  }
}

/// P-37 Identity verification: steps. Identity is confirmed in person.
class IdentityScreen extends StatelessWidget {
  const IdentityScreen({super.key});
  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final st = context.watch<AuthBloc>().state.patient?.identityState ?? '';
    final verified = st == 'identity_verified';
    final steps = [
      (context.t('أنشأت حسابك', 'You created your account'), true),
      (context.t('أحضر بطاقتك القومية إلى مكتب استقبال أي مقدم خدمة على MedMind', 'Bring your national ID to the reception desk of any MedMind provider'), verified),
      (context.t('يتحقق الموظف من هويتك', 'Staff check your identity'), verified),
      (context.t('تُفتح سجلاتك في التطبيق', 'Your records open in the app'), verified),
    ];
    return PageFrame(
      child: Column(children: [
        AppTopBar(title: context.t('توثيق الهوية', 'Identity verification')),
        Expanded(child: ListView(padding: screenPad, children: [
          StatusBanner(kind: verified ? BannerKind.success : BannerKind.info, title: verified ? context.t('هويتك موثّقة', 'Your identity is verified') : context.t('هويتك لم تُوثّق بعد', 'Your identity is not verified yet')),
          const SizedBox(height: T.s400),
          for (var i = 0; i < steps.length; i++)
            Padding(padding: const EdgeInsets.only(bottom: T.s300), child: AppCard(child: Row(children: [
              CircleAvatar(radius: 14, backgroundColor: steps[i].$2 ? T.forest700 : T.lime150, child: steps[i].$2 ? const Icon(Icons.check, size: 16, color: Colors.white) : Text('${i + 1}', style: AppText.labelS(ar, T.forest700))),
              const SizedBox(width: T.s300),
              Expanded(child: Text(steps[i].$1, style: AppText.bodyM(ar))),
            ]))),
          Text(context.t('لا يوجد توثيق عبر الإنترنت. هذا يحمي بياناتك الطبية.', 'There is no online verification. This protects your medical data.'), style: AppText.helper(ar)),
        ])),
      ]),
    );
  }
}

/// P-38 Contacts.
class ContactsScreen extends StatelessWidget {
  const ContactsScreen({super.key});
  @override
  Widget build(BuildContext context) => _ListPage<ContactItem>(
        title: context.t('وسائل التواصل', 'Contact details'),
        loader: (r) => r.contacts(),
        bottom: (c, reload) => AppButton(label: c.t('إضافة بريد إلكتروني', 'Add an email'), icon: Icons.add, onPressed: () async {
          await showAppSheet(c, title: c.t('إضافة بريد إلكتروني', 'Add an email'), builder: (_) => _AddEmail(repo: c.read<AccountRepository>()));
          await reload();
        }),
        builder: (c, l, reload) => l.isEmpty
            ? EmptyState(icon: Icons.alternate_email, title: c.t('لا وسائل تواصل', 'No contact details'))
            : ListGroup(children: [
                for (final x in l)
                  NavRow(
                    title: x.masked, subtitle: x.isPhone ? c.t('هاتف', 'Phone') : c.t('بريد إلكتروني', 'Email'), icon: x.isPhone ? Icons.phone_outlined : Icons.mail_outline, chevron: !x.verified,
                    trailing: x.verified ? StatusPill(c.t('موثّق', 'Verified'), tone: Tone.success, icon: Icons.check) : StatusPill(c.t('تحقق', 'Verify')),
                    onTap: x.verified ? null : () async {
                      await showAppSheet(c, title: c.t('تأكيد البريد', 'Confirm email'), builder: (_) => _VerifyContact(repo: c.read<AccountRepository>(), id: x.id));
                      await reload();
                    },
                  ),
              ]),
      );
}

class _AddEmail extends StatefulWidget {
  const _AddEmail({required this.repo});
  final AccountRepository repo;
  @override
  State<_AddEmail> createState() => _AddEmailState();
}

class _AddEmailState extends State<_AddEmail> {
  final _c = TextEditingController();
  bool _busy = false;
  String? _err;
  @override
  void dispose() { _c.dispose(); super.dispose(); }
  @override
  Widget build(BuildContext context) => Column(mainAxisSize: MainAxisSize.min, children: [
        AppTextField(controller: _c, label: context.t('البريد الإلكتروني', 'Email'), keyboardType: TextInputType.emailAddress, errorText: _err, mono: true),
        const SizedBox(height: T.s400),
        AppButton(label: context.t('إرسال رمز التأكيد', 'Send code'), loading: _busy, onPressed: () async {
          final v = _c.text.trim();
          if (!RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$').hasMatch(v)) { setState(() => _err = context.t('بريد غير صالح', 'Invalid email')); return; }
          setState(() { _busy = true; _err = null; });
          try {
            final item = await widget.repo.addEmail(v);
            if (!mounted) return;
            Navigator.pop(context);
            await showAppSheet(context, title: context.t('تأكيد البريد', 'Confirm email'), builder: (_) => _VerifyContact(repo: widget.repo, id: item.id));
          } catch (_) {
            if (mounted) setState(() { _busy = false; _err = context.t('تعذّرت الإضافة', "Couldn't add it"); });
          }
        }),
        const SizedBox(height: T.s300),
      ]);
}

class _VerifyContact extends StatefulWidget {
  const _VerifyContact({required this.repo, required this.id});
  final AccountRepository repo;
  final String id;
  @override
  State<_VerifyContact> createState() => _VerifyContactState();
}

class _VerifyContactState extends State<_VerifyContact> {
  final _c = TextEditingController();
  bool _busy = false, _bad = false;
  @override
  void dispose() { _c.dispose(); super.dispose(); }
  Future<void> _go() async {
    if (_c.text.length < 6) return;
    setState(() { _busy = true; _bad = false; });
    try {
      await widget.repo.verifyContact(widget.id, _c.text);
      if (mounted) Navigator.pop(context);
    } catch (_) {
      if (mounted) setState(() { _busy = false; _bad = true; });
    }
  }
  @override
  Widget build(BuildContext context) => Column(mainAxisSize: MainAxisSize.min, children: [
        Text(context.t('أدخل الرمز المكوّن من 6 أرقام المرسل إلى بريدك', 'Enter the 6-digit code we sent to your email'), style: AppText.bodyS(context.isAr)),
        const SizedBox(height: T.s400),
        OtpInput(controller: _c, error: _bad, onCompleted: _go),
        if (_bad) Padding(padding: const EdgeInsets.only(top: T.s200), child: Text(context.t('الرمز غير صحيح', 'Wrong code'), style: AppText.helper(context.isAr, T.terra500))),
        const SizedBox(height: T.s400),
        AppButton(label: context.t('تأكيد', 'Confirm'), loading: _busy, onPressed: _go),
        const SizedBox(height: T.s300),
      ]);
}

/// P-39 Notification preferences.
class NotificationPrefsScreen extends StatelessWidget {
  const NotificationPrefsScreen({super.key});
  String _name(BuildContext c, String ch) {
    switch (ch.toLowerCase()) {
      case 'sms': return c.t('رسائل SMS', 'SMS');
      case 'email': return c.t('البريد الإلكتروني', 'Email');
      case 'whatsapp': return 'WhatsApp';
      case 'push': return c.t('إشعارات التطبيق', 'App notifications');
      default: return ch;
    }
  }
  @override
  Widget build(BuildContext context) => _ListPage<PrefItem>(
        title: context.t('التنبيهات', 'Notifications'),
        loader: (r) => r.prefs(),
        builder: (c, l, reload) => l.isEmpty
            ? EmptyState(icon: Icons.notifications_none, title: c.t('لا قنوات متاحة', 'No channels available'))
            : ListGroup(children: [
                for (final p in l)
                  NavRow(title: _name(c, p.channel), icon: Icons.notifications_none, chevron: false, trailing: AppSwitch(value: p.optIn, onChanged: (v) => _guard(c, () async {
                    await c.read<AccountRepository>().setPref(p.copyWith(optIn: v));
                    await reload();
                  }))),
              ]),
      );
}

/// P-40 Emergency contacts (max 5).
class EmergencyContactsScreen extends StatelessWidget {
  const EmergencyContactsScreen({super.key});
  @override
  Widget build(BuildContext context) => _ListPage<EmergencyContact>(
        title: context.t('جهات اتصال الطوارئ', 'Emergency contacts'),
        loader: (r) => r.emergency(),
        intro: Text(context.t('حتى 5 أشخاص يمكن لمقدم الخدمة الاتصال بهم عند الضرورة.', 'Up to 5 people a provider can call if needed.'), style: AppText.bodyS(context.isAr)),
        bottom: (c, reload) => AppButton(label: c.t('إضافة جهة اتصال', 'Add a contact'), icon: Icons.add, onPressed: () async {
          final n = c.read<_L<EmergencyContact>>().state.data?.length ?? 0;
          if (n >= 5) { toast(c, c.t('الحد الأقصى 5 جهات', 'Maximum is 5 contacts')); return; }
          await showAppSheet(c, title: c.t('جهة اتصال جديدة', 'New contact'), builder: (_) => _AddEmergency(repo: c.read<AccountRepository>()));
          await reload();
        }),
        builder: (c, l, reload) => l.isEmpty
            ? EmptyState(icon: Icons.contact_phone_outlined, title: c.t('لا جهات اتصال بعد', 'No contacts yet'))
            : ListGroup(children: [
                for (final e in l)
                  NavRow(title: e.name, subtitle: '${e.relationship ?? ''}${e.relationship == null ? '' : ' · '}${e.phoneMasked}', icon: Icons.person_outline, chevron: false,
                      trailing: IconButton(icon: const Icon(Icons.delete_outline, color: T.textSecondary), onPressed: () async {
                        final ok = await confirmDialog(c, title: c.t('حذف جهة الاتصال؟', 'Remove this contact?'), body: e.name, confirm: c.t('حذف', 'Remove'), cancel: c.t('إلغاء', 'Cancel'));
                        if (ok && c.mounted) await _guard(c, () async { await c.read<AccountRepository>().removeEmergency(e.id); await reload(); });
                      })),
              ]),
      );
}

class _AddEmergency extends StatefulWidget {
  const _AddEmergency({required this.repo});
  final AccountRepository repo;
  @override
  State<_AddEmergency> createState() => _AddEmergencyState();
}

class _AddEmergencyState extends State<_AddEmergency> {
  final _n = TextEditingController(), _r = TextEditingController(), _p = TextEditingController();
  bool _busy = false;
  String? _err;
  @override
  void dispose() { _n.dispose(); _r.dispose(); _p.dispose(); super.dispose(); }
  @override
  Widget build(BuildContext context) => Column(mainAxisSize: MainAxisSize.min, children: [
        AppTextField(controller: _n, label: context.t('الاسم', 'Name')),
        const SizedBox(height: T.s300),
        AppTextField(controller: _r, label: context.t('صلة القرابة', 'Relationship')),
        const SizedBox(height: T.s300),
        AppTextField(controller: _p, label: context.t('رقم الهاتف', 'Phone'), keyboardType: TextInputType.phone, mono: true, errorText: _err),
        const SizedBox(height: T.s400),
        AppButton(label: context.t('حفظ', 'Save'), loading: _busy, onPressed: () async {
          if (_n.text.trim().isEmpty || _p.text.trim().length < 8) { setState(() => _err = context.t('أكمل الاسم والهاتف', 'Enter a name and phone')); return; }
          setState(() { _busy = true; _err = null; });
          try {
            await widget.repo.addEmergency(name: _n.text.trim(), relationship: _r.text.trim().isEmpty ? null : _r.text.trim(), phone: _p.text.trim());
            if (mounted) Navigator.pop(context);
          } catch (_) {
            if (mounted) setState(() { _busy = false; _err = context.t('تعذّر الحفظ', "Couldn't save"); });
          }
        }),
        const SizedBox(height: T.s300),
      ]);
}

/// P-41 Consents.
class ConsentsScreen extends StatelessWidget {
  const ConsentsScreen({super.key});
  String _type(BuildContext c, String t) {
    switch (t) {
      case 'data_sharing': return c.t('مشاركة البيانات', 'Data sharing');
      case 'marketing': return c.t('الرسائل التسويقية', 'Marketing messages');
      case 'research': return c.t('الأبحاث', 'Research');
      default: return t;
    }
  }
  @override
  Widget build(BuildContext context) => _ListPage<ConsentItem>(
        title: context.t('الموافقات', 'Consents'),
        loader: (r) => r.consents(),
        builder: (c, l, reload) => l.isEmpty
            ? EmptyState(icon: Icons.fact_check_outlined, title: c.t('لا موافقات مسجلة', 'No consents recorded'))
            : ListGroup(children: [
                for (final x in l)
                  NavRow(title: _type(c, x.type), subtitle: x.validTo == null ? null : '${c.t('حتى', 'Until')} ${Fmt.dayMonth(x.validTo!, c.isAr)}', icon: Icons.fact_check_outlined, chevron: false,
                      trailing: AppSwitch(value: x.granted, onChanged: (v) => _guard(c, () async {
                        await c.read<AccountRepository>().setConsent(providerId: x.providerId, type: x.type, granted: v);
                        await reload();
                      }))),
              ]),
      );
}

/// P-42 Access grants.
class AccessGrantsScreen extends StatelessWidget {
  const AccessGrantsScreen({super.key});
  @override
  Widget build(BuildContext context) => _ListPage<GrantItem>(
        title: context.t('من يمكنه رؤية بياناتي', 'Who can see my data'),
        loader: (r) => r.grants(),
        bottom: (c, reload) => AppButton(label: c.t('منح وصول', 'Grant access'), icon: Icons.add, onPressed: () async {
          await showAppSheet(c, title: c.t('منح وصول', 'Grant access'), builder: (_) => _NewGrant(repo: c.read<AccountRepository>(), disc: c.read<DiscoveryRepository>()));
          await reload();
        }),
        builder: (c, l, reload) {
          final act = l.where((g) => g.active).toList();
          return act.isEmpty
              ? EmptyState(icon: Icons.share_outlined, title: c.t('لا أحد لديه وصول إضافي', 'No extra access granted'))
              : ListGroup(children: [
                  for (final g in act)
                    NavRow(title: g.scope, subtitle: g.expiresAt == null ? c.t('بدون انتهاء', 'No expiry') : '${c.t('ينتهي', 'Expires')} ${Fmt.dayMonth(g.expiresAt!, c.isAr)}', icon: Icons.share_outlined, chevron: false,
                        trailing: TextButton(onPressed: () async {
                          final ok = await confirmDialog(c, title: c.t('إلغاء الوصول؟', 'Revoke access?'), body: c.t('لن يتمكن من رؤية بياناتك بعد الآن.', 'They will no longer see your data.'), confirm: c.t('إلغاء الوصول', 'Revoke'), cancel: c.t('رجوع', 'Back'));
                          if (ok && c.mounted) await _guard(c, () async { await c.read<AccountRepository>().revokeGrant(g.id); await reload(); });
                        }, child: Text(c.t('إلغاء', 'Revoke'), style: AppText.labelM(c.isAr, T.terra500)))),
                ]);
        },
      );
}

class _NewGrant extends StatefulWidget {
  const _NewGrant({required this.repo, required this.disc});
  final AccountRepository repo;
  final DiscoveryRepository disc;
  @override
  State<_NewGrant> createState() => _NewGrantState();
}

class _NewGrantState extends State<_NewGrant> {
  List<Provider> _ps = [];
  Provider? _owner, _grantee;
  String _scope = 'reports';
  bool _busy = false, _loading = true;
  @override
  void initState() {
    super.initState();
    widget.disc.publicProviders().then((r) { if (mounted) setState(() { _ps = r.data; _loading = false; }); });
  }
  Widget _pick(String label, Provider? v, ValueChanged<Provider?> on) => DropdownButtonFormField<Provider>(
        initialValue: v, isExpanded: true, decoration: InputDecoration(labelText: label),
        items: [for (final p in _ps) DropdownMenuItem(value: p, child: Text(p.name, overflow: TextOverflow.ellipsis))], onChanged: on);
  @override
  Widget build(BuildContext context) {
    if (_loading) return const Padding(padding: EdgeInsets.all(T.s500), child: Center(child: CircularProgressIndicator()));
    return Column(mainAxisSize: MainAxisSize.min, children: [
      _pick(context.t('مقدم الخدمة صاحب السجل', 'Provider that holds the record'), _owner, (v) => setState(() => _owner = v)),
      const SizedBox(height: T.s300),
      _pick(context.t('مقدم الخدمة المسموح له', 'Provider who may see it'), _grantee, (v) => setState(() => _grantee = v)),
      const SizedBox(height: T.s300),
      SegmentTabs(labels: [context.t('التقارير', 'Reports'), context.t('كل السجلات', 'All records')], index: _scope == 'reports' ? 0 : 1, onChanged: (i) => setState(() => _scope = i == 0 ? 'reports' : 'all')),
      const SizedBox(height: T.s400),
      AppButton(label: context.t('منح الوصول', 'Grant access'), loading: _busy, onPressed: _owner == null || _grantee == null ? null : () async {
        setState(() => _busy = true);
        await _guard(context, () => widget.repo.createGrant(ownerProviderId: _owner!.id, granteeProviderId: _grantee!.id, scope: _scope, expiresAt: DateTime.now().add(const Duration(days: 90))));
        if (mounted) Navigator.pop(context);
      }),
      const SizedBox(height: T.s300),
    ]);
  }
}

/// P-43 My data: export request and request history.
class MyDataScreen extends StatelessWidget {
  const MyDataScreen({super.key});
  @override
  Widget build(BuildContext context) => _ListPage<DataRequest>(
        title: context.t('بياناتي', 'My data'),
        loader: (r) => r.dataRequests(),
        intro: Text(context.t('اطلب نسخة من بياناتك. يصلك إشعار عندما تكون جاهزة.', 'Ask for a copy of your data. You get a notice when it is ready.'), style: AppText.bodyS(context.isAr)),
        bottom: (c, reload) => AppButton(label: c.t('طلب نسخة من بياناتي', 'Request my data'), icon: Icons.download_outlined, onPressed: () => _guard(c, () async {
          await c.read<AccountRepository>().createDataRequest('export');
          await reload();
          if (c.mounted) toast(c, c.t('تم إرسال طلبك', 'Request sent'));
        })),
        builder: (c, l, reload) => l.isEmpty
            ? EmptyState(icon: Icons.download_outlined, title: c.t('لا طلبات سابقة', 'No earlier requests'))
            : ListGroup(children: [
                for (final r in l)
                  NavRow(title: r.type == 'export' ? c.t('نسخة من البيانات', 'Data export') : r.type, subtitle: r.createdAt == null ? null : Fmt.dayMonth(r.createdAt!, c.isAr), icon: Icons.description_outlined, chevron: false, trailing: StatusPill(r.status)),
              ]),
      );
}
