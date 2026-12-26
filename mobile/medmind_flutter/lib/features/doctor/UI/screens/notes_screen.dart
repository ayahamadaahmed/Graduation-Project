import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/network/api_exception.dart';
import '../../../../core/state/load_cubit.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/util/fmt.dart';
import '../../../../core/widgets/app_button.dart';
import '../../../../core/widgets/kit.dart';
import '../../../../core/widgets/status_banner.dart';
import '../../data/doctor_models.dart';
import '../../data/doctor_repository.dart';
import '../widgets/doctor_kit.dart';
import 'note_editor_screen.dart';

/// D-07. Clinical notes for the patient, optionally filtered to one visit.
class NotesScreen extends StatefulWidget {
  const NotesScreen({super.key, required this.patient, this.encounterId});
  final PatientRef patient;
  final String? encounterId;
  @override
  State<NotesScreen> createState() => _State();
}

class _State extends State<NotesScreen> {
  late LoadCubit<List<ClinicalNote>> _cubit = _make();

  LoadCubit<List<ClinicalNote>> _make() => LoadCubit<List<ClinicalNote>>(
      () async => Result(await context.read<DoctorRepository>().notes(
          widget.patient.id,
          encounterId: widget.encounterId)));

  @override
  void dispose() {
    _cubit.close();
    super.dispose();
  }

  Future<void> _new() async {
    final created = await pushIn<bool>(
        context,
        NoteEditorScreen(
            patient: widget.patient, encounterId: widget.encounterId));
    if (created == true) _cubit.load(silent: true);
  }

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return PageFrame(
      bottom: BottomBar(
          child: AppButton(label: context.t('ملاحظة جديدة', 'New note'), onPressed: _new)),
      child: Column(children: [
        AppTopBar(title: context.t('الملاحظات السريرية', 'Clinical notes')),
        Expanded(
          child: BlocProvider.value(
            value: _cubit,
            child: BlocBuilder<LoadCubit<List<ClinicalNote>>, Load<List<ClinicalNote>>>(
              builder: (context, load) => LoadView<List<ClinicalNote>>(
                load: load,
                onRetry: () => _cubit.load(),
                builder: (context, notes) => notes.isEmpty
                    ? EmptyState(
                        icon: Icons.edit_note,
                        title: context.t('لا ملاحظات', 'No notes yet'),
                        body: context.t('اكتب ملاحظة ووقّعها لتظهر في سجل المريض.',
                            'Write and sign a note to add it to the record.'))
                    : ListView(padding: screenPad, children: [
                        const SizedBox(height: T.s300),
                        for (final n in notes)
                          Padding(
                            padding: const EdgeInsets.only(bottom: T.s300),
                            child: AppCard(
                              onTap: () => _open(context, n),
                              child: Column(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    Row(children: [
                                      Expanded(
                                          child: Text(
                                              n.title ??
                                                  (n.type == 'soap'
                                                      ? context.t('ملاحظة SOAP', 'SOAP note')
                                                      : context.t('ملاحظة', 'Note')),
                                              style: AppText.heading(ar))),
                                      doctorStatusPill(context, n.status),
                                    ]),
                                    const SizedBox(height: 4),
                                    Text(n.text,
                                        style: AppText.bodyS(ar),
                                        maxLines: 2,
                                        overflow: TextOverflow.ellipsis),
                                    const SizedBox(height: 4),
                                    Text(
                                      [
                                        n.doctor(ar),
                                        Fmt.dateTime(n.createdAt) == null
                                            ? n.createdAt
                                            : Fmt.dayMonth(
                                                Fmt.dateTime(n.createdAt)!, ar),
                                      ].whereType<String>().where((e) => e.isNotEmpty).join(' · '),
                                      style: AppText.helper(ar),
                                    ),
                                  ]),
                            ),
                          ),
                      ]),
              ),
            ),
          ),
        ),
      ]),
    );
  }

  void _open(BuildContext context, ClinicalNote note) {
    showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      backgroundColor: T.bgSecondary,
      shape: const RoundedRectangleBorder(
          borderRadius: BorderRadius.vertical(top: Radius.circular(T.rXl))),
      builder: (c) => DraggableScrollableSheet(
        expand: false,
        initialChildSize: .7,
        maxChildSize: .95,
        builder: (c, scroll) => _NoteSheet(
          note: note,
          patient: widget.patient,
          onSigned: () => _cubit.load(silent: true),
        ),
      ),
    );
  }
}

class _NoteSheet extends StatefulWidget {
  const _NoteSheet({required this.note, required this.patient, required this.onSigned});
  final ClinicalNote note;
  final PatientRef patient;
  final VoidCallback onSigned;
  @override
  State<_NoteSheet> createState() => _NoteSheetState();
}

class _NoteSheetState extends State<_NoteSheet> {
  bool _busy = false;
  ApiException? _error;
  late bool _signed = widget.note.isSigned;

  Future<void> _sign() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await context
          .read<DoctorRepository>()
          .signNote(widget.patient.id, widget.note.noteId);
      if (!mounted) return;
      setState(() {
        _busy = false;
        _signed = true;
      });
      widget.onSigned();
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
    final n = widget.note;
    return ListView(
      controller: ScrollController(),
      padding: const EdgeInsets.all(T.s500),
      children: [
        Row(children: [
          Expanded(child: Text(n.title ?? context.t('ملاحظة', 'Note'), style: AppText.titleSection(ar))),
          doctorStatusPill(context, _signed ? 'signed' : n.status),
        ]),
        const SizedBox(height: T.s300),
        Text(n.text, style: AppText.bodyM(ar)),
        const SizedBox(height: T.s400),
        if (_error != null) ...[
          StatusBanner(
              kind: BannerKind.warning,
              title: _error!.code == 'NETWORK'
                  ? context.t('تعذّر الوصول إلى الخادم.', 'Cannot reach the server.')
                  : _error!.message),
          const SizedBox(height: T.s300),
        ],
        if (!_signed)
          AppButton(
            label: context.t('توقيع الملاحظة', 'Sign note'),
            loading: _busy,
            onPressed: _busy ? null : _sign,
          ),
      ],
    );
  }
}
