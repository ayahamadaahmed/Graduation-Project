import 'dart:async';

import 'package:flutter/material.dart';
import 'package:livekit_client/livekit_client.dart' as lk;
import 'package:wakelock_plus/wakelock_plus.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/network/api_exception.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/util/fmt.dart';
import '../../../../core/widgets/kit.dart';
import '../../../../core/widgets/status_banner.dart';
import '../../data/teleconsult_models.dart';

/// The live room. It only exists once our backend has handed us a room token;
/// there is no simulated call anywhere in this screen.
class CallScreen extends StatefulWidget {
  const CallScreen({
    super.key,
    required this.access,
    required this.counterpart,
    required this.encounterNo,
    required this.isDoctor,
    required this.onEndVisit,
  });

  final TeleconsultAccess access;
  final String counterpart;
  final String encounterNo;
  final bool isDoctor;
  final Future<void> Function() onEndVisit;

  @override
  State<CallScreen> createState() => _State();
}

class _State extends State<CallScreen> {
  final lk.Room _room = lk.Room();
  Timer? _ticker;
  int _seconds = 0;
  bool _connected = false;
  bool _muted = false;
  bool _cameraOn = true;
  bool _ending = false;
  ApiException? _error;

  @override
  void initState() {
    super.initState();
    _room.addListener(_onRoom);
    _connect();
  }

  void _onRoom() {
    if (mounted) setState(() {});
  }

  Future<void> _connect() async {
    try {
      await _room.connect(widget.access.livekitUrl, widget.access.token);
      await _room.localParticipant?.setCameraEnabled(true);
      await _room.localParticipant?.setMicrophoneEnabled(true);
      await WakelockPlus.enable();
      _ticker = Timer.periodic(const Duration(seconds: 1), (_) {
        if (mounted) setState(() => _seconds++);
      });
      if (!mounted) return;
      setState(() => _connected = true);
    } catch (e) {
      if (!mounted) return;
      setState(() => _error = ApiException(
            code: 'call-failed',
            message: e.toString(),
          ));
    }
  }

  Future<void> _leave() async {
    _ticker?.cancel();
    try {
      await _room.disconnect();
    } catch (_) {
      // Already gone.
    }
    try {
      await WakelockPlus.disable();
    } catch (_) {}
  }

  @override
  void dispose() {
    _ticker?.cancel();
    _room.removeListener(_onRoom);
    _room.disconnect();
    _room.dispose();
    WakelockPlus.disable();
    super.dispose();
  }

  lk.VideoTrack? _trackOf(lk.Participant? p) {
    if (p == null) return null;
    for (final pub in p.videoTrackPublications) {
      final t = pub.track;
      if (t is lk.VideoTrack && !pub.muted) return t;
    }
    return null;
  }

  lk.RemoteParticipant? get _remote {
    for (final p in _room.remoteParticipants.values) {
      if (_trackOf(p) != null) return p;
    }
    return _room.remoteParticipants.isEmpty
        ? null
        : _room.remoteParticipants.values.first;
  }

  String get _clock {
    final m = (_seconds ~/ 60).toString().padLeft(2, '0');
    final s = (_seconds % 60).toString().padLeft(2, '0');
    return '$m:$s';
  }

  String _quality(lk.ConnectionQuality q, BuildContext context) {
    switch (q) {
      case lk.ConnectionQuality.excellent:
      case lk.ConnectionQuality.good:
        return context.t('اتصال جيد', 'Good connection');
      case lk.ConnectionQuality.poor:
        return context.t('الاتصال ضعيف', 'Weak connection');
      default:
        return context.t('جارٍ قياس الاتصال', 'Checking connection');
    }
  }

  Future<void> _endAsDoctor() async {
    final ok = await confirmDialog(
      context,
      title: context.t('إنهاء الزيارة', 'End the visit'),
      body: context.t(
        'ستُغلق الغرفة وتُسجَّل مدة الزيارة. لا يمكن استئناف المكالمة بعد ذلك.',
        'The room closes and the visit duration is recorded. The call cannot be resumed after this.',
      ),
      confirm: context.t('إنهاء الزيارة', 'End the visit'),
      cancel: context.t('متابعة المكالمة', 'Keep the call'),
    );
    if (ok != true) return;
    setState(() => _ending = true);
    await widget.onEndVisit();
    await _leave();
    if (!mounted) return;
    Navigator.of(context).pop();
  }

  Future<void> _leaveAsPatient() async {
    final ok = await confirmDialog(
      context,
      title: context.t('مغادرة المكالمة', 'Leave the call'),
      body: context.t(
        'ستخرج من الغرفة، والزيارة تبقى مفتوحة ويمكنك الرجوع إليها.',
        'You leave the room. The visit stays open and you can come back to it.',
      ),
      confirm: context.t('مغادرة', 'Leave'),
      cancel: context.t('متابعة المكالمة', 'Keep the call'),
      destructive: false,
    );
    if (ok != true) return;
    await _leave();
    if (!mounted) return;
    Navigator.of(context).pop();
  }

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final remote = _remote;
    final remoteTrack = _trackOf(remote);
    final localTrack = _trackOf(_room.localParticipant);
    return PopScope(
      canPop: false,
      onPopInvokedWithResult: (didPop, _) {
        if (didPop) return;
        widget.isDoctor ? _endAsDoctor() : _leaveAsPatient();
      },
      child: Scaffold(
        backgroundColor: T.forest950,
        body: Stack(children: [
          Positioned.fill(
            child: remoteTrack != null
                ? lk.VideoTrackRenderer(remoteTrack, fit: lk.VideoViewFit.cover)
                : Container(
                    color: T.forest900,
                    alignment: Alignment.center,
                    child: Column(mainAxisAlignment: MainAxisAlignment.center, children: [
                      Avatar(Fmt.initials(widget.counterpart, ar), size: 88, onDark: true),
                      const SizedBox(height: T.s400),
                      Text(
                        _connected
                            ? context.t('بانتظار الفيديو...', 'Waiting for video...')
                            : context.t('جارٍ الاتصال بالغرفة...', 'Connecting to the room...'),
                        style: AppText.bodyM(ar, T.textOnFocusSecondary),
                      ),
                    ]),
                  ),
          ),
          SafeArea(
            child: Column(children: [
              Padding(
                padding: const EdgeInsets.fromLTRB(T.s400, T.s300, T.s400, 0),
                child: Row(children: [
                  RoundIconButton(
                    Icons.close,
                    onDark: true,
                    label: context.t('رجوع', 'Back'),
                    onTap: () => widget.isDoctor ? _endAsDoctor() : _leaveAsPatient(),
                  ),
                  const SizedBox(width: T.s300),
                  Expanded(
                    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      Text(widget.counterpart,
                          style: AppText.heading(ar, T.textOnFocusPrimary),
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis),
                      Text(
                        _connected
                            ? '$_clock · ${_quality(_room.remoteParticipants.isEmpty ? lk.ConnectionQuality.unknown : _room.remoteParticipants.values.first.connectionQuality, context)}'
                            : context.t('جارٍ الاتصال...', 'Connecting...'),
                        style: AppText.labelS(ar, T.textOnFocusSecondary),
                      ),
                    ]),
                  ),
                  Container(
                    padding: const EdgeInsets.symmetric(horizontal: T.s200, vertical: 4),
                    decoration: BoxDecoration(
                      color: Colors.black.withValues(alpha: .35),
                      borderRadius: BorderRadius.circular(T.rS),
                    ),
                    child: Text(
                      widget.encounterNo,
                      style: AppText.labelS(ar, T.textOnFocusSecondary),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                    ),
                  ),
                ]),
              ),
              const Spacer(),
              if (_error != null)
                Padding(
                  padding: const EdgeInsets.all(T.s400),
                  child: StatusBanner(
                    kind: BannerKind.error,
                    title: context.t('تعذّر الاتصال بالغرفة', "Couldn't connect to the room"),
                    body: context.t(
                      'لم تبدأ المكالمة. تحقق من الشبكة ثم ارجع للغرفة وحاول مرة أخرى.',
                      'The call did not start. Check your network, go back to the room and try again.',
                    ),
                  ),
                ),
              if (localTrack != null)
                Align(
                  alignment: AlignmentDirectional.bottomEnd,
                  child: Padding(
                    padding: const EdgeInsets.symmetric(horizontal: T.s400),
                    child: ClipRRect(
                      borderRadius: BorderRadius.circular(T.rL),
                      child: SizedBox(
                        width: 108,
                        height: 150,
                        child: lk.VideoTrackRenderer(localTrack, fit: lk.VideoViewFit.cover),
                      ),
                    ),
                  ),
                ),
              const SizedBox(height: T.s300),
              Container(
                margin: const EdgeInsets.all(T.s400),
                padding: const EdgeInsets.symmetric(vertical: T.s300, horizontal: T.s400),
                decoration: BoxDecoration(
                  color: Colors.black.withValues(alpha: .45),
                  borderRadius: BorderRadius.circular(T.rXl),
                ),
                child: Row(mainAxisAlignment: MainAxisAlignment.spaceEvenly, children: [
                  _Control(
                    icon: _muted ? Icons.mic_off : Icons.mic,
                    label: _muted ? context.t('تشغيل الصوت', 'Unmute') : context.t('كتم', 'Mute'),
                    onTap: () async {
                      final next = !_muted;
                      await _room.localParticipant?.setMicrophoneEnabled(!next);
                      if (mounted) setState(() => _muted = next);
                    },
                  ),
                  _Control(
                    icon: _cameraOn ? Icons.videocam : Icons.videocam_off,
                    label: _cameraOn ? context.t('إيقاف الكاميرا', 'Camera off') : context.t('تشغيل الكاميرا', 'Camera on'),
                    onTap: () async {
                      final next = !_cameraOn;
                      await _room.localParticipant?.setCameraEnabled(next);
                      if (mounted) setState(() => _cameraOn = next);
                    },
                  ),
                  _Control(
                    icon: Icons.cameraswitch_outlined,
                    label: context.t('تبديل الكاميرا', 'Switch camera'),
                    onTap: () async {
                      try {
                        final devices = await lk.Hardware.instance.videoInputs();
                        if (devices.length < 2) {
                          if (mounted) toast(context, context.t('لا توجد كاميرا أخرى', 'No other camera'));
                          return;
                        }
                        final current = lk.Hardware.instance.selectedVideoInput;
                        final i = devices.indexWhere((d) => d.deviceId == current?.deviceId);
                        final next = devices[(i + 1) % devices.length];
                        await _room.setVideoInputDevice(next);
                      } catch (_) {
                        if (mounted) toast(context, context.t('لا توجد كاميرا أخرى', 'No other camera'));
                      }
                    },
                  ),
                  _Control(
                    icon: widget.isDoctor ? Icons.call_end : Icons.logout,
                    label: widget.isDoctor
                        ? context.t('إنهاء الزيارة', 'End visit')
                        : context.t('مغادرة', 'Leave'),
                    danger: true,
                    busy: _ending,
                    onTap: widget.isDoctor ? _endAsDoctor : _leaveAsPatient,
                  ),
                ]),
              ),
            ]),
          ),
        ]),
      ),
    );
  }
}

class _Control extends StatelessWidget {
  const _Control({
    required this.icon,
    required this.label,
    required this.onTap,
    this.danger = false,
    this.busy = false,
  });

  final IconData icon;
  final String label;
  final VoidCallback onTap;
  final bool danger;
  final bool busy;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      button: true,
      label: label,
      child: InkWell(
        borderRadius: BorderRadius.circular(T.rXl),
        onTap: busy ? null : onTap,
        child: Padding(
          padding: const EdgeInsets.all(T.s200),
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            Container(
              width: 52,
              height: 52,
              decoration: BoxDecoration(
                color: danger ? T.destructive : Colors.white.withValues(alpha: .14),
                shape: BoxShape.circle,
              ),
              child: busy
                  ? const Padding(
                      padding: EdgeInsets.all(14),
                      child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white),
                    )
                  : Icon(icon, color: Colors.white, size: 24),
            ),
            const SizedBox(height: 6),
            SizedBox(
              width: 78,
              child: Text(
                label,
                textAlign: TextAlign.center,
                maxLines: 2,
                style: AppText.labelS(context.isAr, T.textOnFocusSecondary),
              ),
            ),
          ]),
        ),
      ),
    );
  }
}
