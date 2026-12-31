"""How a committed utterance gets its speaker in production.

The tested engine attributes an utterance to a person only when ACOUSTIC evidence agrees with the track's owner (``track_voice_checked``). Without
measured voice profiles of the real doctor and patient (not available yet: a recorded blocker) the engine ends every line ``unknown`` (``insufficient_audio``)
and the doctor assigns the speakers. Two modes, chosen by the deployment, never by a request:

``unknown_only``  the engine exactly as tested. Every line is ``unknown``; the SOAP draft is generated with unconfirmed speakers and the doctor confirms
                  them (``correct_speakers``).
``track_owner``   (default) a line from a track whose owner MedMind VERIFIED (a live join grant: a logged-in doctor, or the patient's phone-verified
                  credential), with no second device, no leakage and no overlap, is attributed to that owner by method ``track_owner``. It is labelled as an
                  automatic, weaker identification (the SOAP input marks it ``speaker_inferred``, below the confidence the grounding rules need for
                  clinician-only statements) and the doctor can still correct it. Overlapping speech, an unresolved or revoked source and a second device
                  stay ``unknown``. Nothing here checks a voice.
"""
from __future__ import annotations

import dataclasses
from typing import Union

from medscribe_livekit.engine.attribution import TrackAttributionEngine
from medscribe_livekit.engine.contracts import Attribution, Dropped, ResolvedOwner, UtteranceCandidate

MODES = ("unknown_only", "track_owner")
TRACK_OWNER_METHOD = "track_owner"
TRACK_OWNER_CONFIDENCE = 0.6        # what the SOAP input says about such a line: automatic, not confirmed (grounding only trusts >= its own high floor)


class TrackOwnerAttributionEngine(TrackAttributionEngine):
    def attribute(self, c: UtteranceCandidate) -> Union[Attribution, Dropped]:
        result = super().attribute(c)
        if (isinstance(result, Attribution) and result.status == "unknown" and result.reason == "insufficient_audio"
                and result.evidence_codes == ("no_acoustic_evidence",) and isinstance(c.source, ResolvedOwner)
                and not c.second_device and not c.overlap and c.leakage is None):
            return dataclasses.replace(result, status="attributed", participant_seq=c.source.participant_seq, role=c.source.role, reason=None,
                                       method=TRACK_OWNER_METHOD, provisional_score=None, evidence_codes=("track_owner", "voice_unchecked"))
        return result


def engine_for(mode: str) -> TrackAttributionEngine:
    if mode == "unknown_only":
        return TrackAttributionEngine()
    if mode == "track_owner":
        return TrackOwnerAttributionEngine()
    raise ValueError("attribution mode must be unknown_only or track_owner")
