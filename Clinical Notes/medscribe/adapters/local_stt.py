"""The SEGMENTED speech-to-text adapter, behind ``SpeechToTextPort``: it finds the speech in a recording, has each stretch recognised, and (optionally)
labels each stretch with the voice that spoke it. WHO recognises the words is the ``SegmentTranscriber`` it is given:

* a local engine (``medscribe_live.sherpa_engine.build_local_stt``, Whisper): RETAINED, NOT part of the intended workflow; the recording then never leaves this computer;
* the Hamsa segment transcriber (in the Hamsa boundary module): the INTENDED workflow. Each stretch of speech goes to the provider on its
  own, and only when the provider's privacy gate is open (``gate`` below is asked at every ``open_stream``). The words are Hamsa's; the speech finding and
  the voice labels are this computer's. The module name is historical.

The text below describes the local case; the same rules hold with any transcriber.

Recorded on this computer: the recording is recognised on this computer and no audio leaves it.

What it is. It turns the audio the voice service gives it into text and, where a diarizer is supplied, into text with speaker groups. It does that
with three engines it is GIVEN (this file knows no model, no library, no file and no network):

* a ``SpeechSegmenter`` that finds where speech is in the audio (voice activity detection);
* a ``SegmentTranscriber`` that turns one stretch of speech into text and says which language it heard;
* optionally a ``DiarizationPort`` that groups the stretches by voice.

``medscribe_live.sherpa_engine`` supplies engines that run Whisper and a speaker-embedding diarizer through sherpa-onnx on the CPU. Tests supply
fakes, which is why a passing unit test here shows this adapter's own rules and nothing about recognition quality. How good the recognition is was
measured with real engines on synthetic speech, and that is reported by ``scripts/evaluate_local_stt.py`` (retained work), not claimed here.

What it keeps honest (the port's rules and the instruction behind this adapter):

* NOTHING IS SCRIPTED. Every word of a result comes from the transcriber's output for the audio it was given. When the transcriber returns nothing,
  there is no segment; the adapter never fills a gap, never repeats a text and never invents a timing. If recognition cannot run, ``open_stream`` raises
  ``SttUnavailable`` or a call raises ``SttFailure`` with a short code: the voice service ends the session and says so. It never falls back to anything;
* the start and end of a segment are the bounds of the speech the segmenter found in this recording (``timestamps = "segment"``): real positions, not
  word times. A segment that had to be cut at a change of voice is cut where the diarizer found the change;
* there is no confidence: the recogniser used reports none, so none is reported (``None``), and the page shows "confidence unknown";
* a speaker label is only ever a diarizer's group (``speaker_0``, ``speaker_1`` ...), never a role. A segment is labelled only when one voice
  clearly covers it; a stretch in which the diarizer found a turn of another voice of the recording is cut where the voice changes (see
  RECORDING_VOICE_MS); a segment that two voices share, or that no voice clearly covers, gets NO label and the doctor assigns it. Without a diarizer, or
  when it fails, no segment has a label (the failure is recorded in the result id as ``:undiarized``, never hidden by a made-up label);
* the language of a segment is the language the transcriber reports, mapped to Arabic or English; anything else is left for the voice service to
  detect from the script of the text;
* audio is held in memory only while the stream lives (the diarizer needs the whole recording) and is dropped at ``finish`` or ``abort``. It is never
  written, logged or sent anywhere. Recognised text is returned once and not kept.

Two ways to recognise, chosen by the caller:

* TWO PASSES (the live path, unchanged): each stretch of speech is recognised whole while the audio arrives (as soon as the speaker pauses);
  at ``finish`` the speaker grouping runs, and a stretch in which the voice changes (fix 4, fix 5) is cut and each piece recognised again.
  The whole-stretch text of such a stretch is thrown away -- and, with a paid recogniser, paid for.
* ONE PASS (``recognise_once_at_end``: the complete-recording path the consultation page uses). While the audio is handed over the speech is
  only FOUND and nothing is sent. At ``finish`` the speaker grouping runs on the whole recording, every stretch is decided exactly as in two
  passes, and only then is each final piece sent, once: the whole stretches first, then the pieces of the cut ones (the order they had). A
  whole stretch is sent with exactly the bytes it had in two passes: the audio held when it was found is recorded with it, and its context,
  its cuts at quiet moments and any halving after a failure look only at that audio. Measured offline on a 317 s consultation: 129 requests
  and 673 billed seconds in two passes, 91 and 383 in one.

Results are withheld until ``finish`` either way: the voice port forbids revising a final result, and the speaker group of a segment is only
known once the whole recording has been heard.
"""

from __future__ import annotations

import asyncio
import hashlib
import math
import struct
import sys
import time
from array import array
from collections import OrderedDict
from dataclasses import dataclass
from typing import Callable, Dict, List, Mapping, Optional, Protocol, Sequence, Tuple

from medscribe.domain.enums import Language
from medscribe.ports.diarization import DiarizationFailure, DiarizationPort, SegmentVoiceEvidence, SpeakerTurn
from medscribe.ports.speech_to_text import (
    MAX_AUDIO_CHUNK_BYTES,
    AudioChunk,
    SttCapabilities,
    SttFailure,
    SttReferenceMatch,
    SttResult,
    SttStream,
    SttUnavailable,
    StreamConfig,
)

SAMPLE_RATE_HZ = 16_000
BYTES_PER_SAMPLE = 2
MS_PER_BYTE_DENOMINATOR = SAMPLE_RATE_HZ * BYTES_PER_SAMPLE
MAX_RECORDING_BYTES = 16 * 60 * SAMPLE_RATE_HZ * BYTES_PER_SAMPLE         # over the 15-minute consultation, so this cap is never the first to trip
MIN_SEGMENT_MS = 300                      # a stretch of speech shorter than this is not sent to the recogniser (it only produces noise words)
PAD_MS = 150                              # context added on each side of a stretch when it is recognised (the speech itself is not padded)
MIN_PIECE_MS = 350                        # when a stretch is cut at a change of voice, no piece is shorter than this
GAP_PIECE_MS = 600                        # a part of a stretch that no voice covers, at least this long, is kept as a piece with no label
MIN_DIARIZED_MS = 1_500                   # below this much audio there is nothing for a diarizer to separate
CALL_TIMEOUT_SECONDS = 600.0              # one call may recognise several stretches of speech on a CPU
MAX_TEXT_CHARS = 8_000
AMBIGUOUS_OVERLAP_MS = 800                # a second voice covering more than this (and 25% of the stretch) makes the stretch shared
AMBIGUOUS_SHARE = 0.25
LABEL_COVERAGE = 0.5                      # a voice must cover at least this share of a stretch to label it
# A gap between voices is not a line of its own (Phase 1, item 4, fix 3, revised after the boundary measurements). When a shared stretch is
# cut where the voice changes, the speaker grouping can leave the pause BETWEEN the two speakers as a piece of its own (a short turn, or the
# start of the next speaker's turn placed before they speak). Sent on its own, such a piece holds no speech -- only PAD_MS of each neighbour's
# speech around room noise -- so the recogniser returns a fragment of the neighbour's word or a word made up from noise. Measured 40 ms by
# 40 ms on the project owner's live recording: at 73.70 s the doctor's "غثيان" ended at 73.68-73.72 s; the piece 73.70-74.31 s sat at the
# room's noise floor (-55 to -58 dBFS, the same as the pauses inside the doctor's own speech) until the patient started at 74.40 s; its
# request included the doctor's last 150 ms and came back as "سيان" -- the end of "غثيان" a second time, under another speaker. At 38.21 s
# the doctor had stopped at 38.00 s and the piece 38.21-38.72 s was noise floor throughout. So a piece of a cut stretch at least
# QUIET_PIECE_DB quieter than the stretch as a whole is NOT cut out: its time is given back to the speech around it (split at its middle
# between two neighbours, or joined to the one neighbour at the edge of the stretch). Nothing is deleted and nothing is decided to be
# "not speech": every millisecond is still recognised, as part of the neighbouring line, and the doctor reviews that text as usual. A short
# answer at speaking level ("أيوه", "لا") is a real piece and keeps its own line and speaker.
QUIET_PIECE_DB = 15.0
# Two people in one line (Phase 1, item 4, fix 5). speaker_for gives a whole stretch to its main voice unless a second voice covers more
# than AMBIGUOUS_OVERLAP_MS AND more than AMBIGUOUS_SHARE of it, so a REAL turn of the other person was swallowed whenever the stretch
# was long. Measured on the project owner's Arabic consultation (diagnose_mixed_lines.py): in the stretch 26.47-44.92 s the speaker
# grouping marked the doctor's question at 34.00-38.48 s (24.7 % of the stretch), in 59.33-74.01 s the patient's question at
# 63.61-67.11 s (24 %); the audio around both sounds like that other voice (0.73 and 0.79 closer to it), yet each stretch became ONE
# line under one speaker. So a stretch is also cut where a voice of the recording (a label holding at least RECORDING_VOICE_MS of
# it) has a turn of at least MIN_PIECE_MS inside it, whatever share of the stretch that is: the speaker grouping found that turn
# from the audio. Each piece then goes to the recogniser with silence, not the other voice, at the cut (fix 4).
RECORDING_VOICE_MS = 3_000
# A turn of the other voice that TOUCHES the start or the end of a stretch must be at least EDGE_TURN_MS (one comparison window of the
# speaker grouping) to cut there, as the speaker grouping itself does not let one window at the edge of a stretch claim a change of
# voice. Measured in the A/B over 25 recordings: the only wrong cut was such an edge turn (a room-simulated Arabic fixture: the
# patient's last 0.7 s and the room's echo, 20.30-21.32 s, given to the doctor -- the speaker model itself heard the doctor there,
# 0.64 against 0.23, so no comparison with the same model could catch it); every real turn found (4.5 s, 3.5 s, a 0.9 s
# interjection) lies inside its stretch, with speech on both sides.
EDGE_TURN_MS = 1_500
# The second look for a hidden short voice (medscribe_live.sherpa_engine.place_hidden_stretch) gives a fresh, single-piece label to
# a short stretch it could not place -- an UNCERTAIN label, not a voice of the recording. Cut out on its own, such a piece splits the
# speech around it (measured: 29.15-29.85 s, inside the patient's sentence with 0.13 s to the next word, sounds like the patient,
# 0.74-0.77, and not the doctor, 0.06-0.08; 33.61-34.00 s is the change from the patient to the doctor). A piece of an uncertain
# label shorter than MINOR_PIECE_MS (one comparison window of the speaker grouping) is therefore not a line of its own when:
# * it lies between two DIFFERENT voices of the recording: it is the change between them, cut at its quietest moment;
# * it lies inside (or at the edge of) ONE voice and the audio around it clearly sounds like that voice (at least SAME_VOICE_SIMILARITY,
#   and SAME_VOICE_MARGIN ahead of every other voice of the recording: the doctor-reference floors were 0.5 and 0.25; a window
#   holding about half another voice was measured at 0.53-0.55): it stays in that voice's line.
# Otherwise it keeps its own line and label for the doctor to assign. Only with a diarizer that can compare (voice_similarities) and a
# recording of at least two voices; a longer uncertain piece is never folded.
MINOR_PIECE_MS = 1_000
SAME_VOICE_SIMILARITY = 0.6
SAME_VOICE_MARGIN = 0.25

SPLIT_SHARE = 0.78                        # a stretch over the limit is cut into parts of about this share of it, so that moving each cut to a quiet place still keeps every part within the limit
SPLIT_WINDOW_SHARE = 0.10                 # a cut may move this share of the limit, to the quietest moment near it
QUIET_FRAME_MS = 50                       # the quietest place is found in frames of this length
BISECT_MIN_MS = 4_000                     # a stretch the provider failed on is split in two only if each half stays at least half of this
BISECT_DEPTH = 2                          # ... and only this many times
BISECT_BUDGET = 4                         # at most this many such splits in one recording: a provider that is simply down is not asked more and more times
BISECT_CODES = frozenset({"stt_timeout", "stt_provider_error", "stt_payload_rejected", "stt_unreachable"})
CACHE_ENTRIES = 512                       # recognised stretches kept in memory so that a retry does not ask the provider again for what it already answered
CACHE_SECONDS = 2 * 60 * 60

# A short, isolated stretch of speech ("yes", "no", "mm-hmm") sent with only the usual PAD_MS of context has been observed, in a real run against Hamsa, to
# get no text back at all (a 390 ms stretch: a status message but never an answer, so the request timed out and failed the WHOLE transcription for one
# clinically tiny moment). A longer conversation has more such short turns, so this is the main reason a long recording failed more often than a short one.
# It cannot be bisected shorter (BISECT_MIN_MS already keeps it out of that path), so instead the REQUEST is padded with SILENCE (never a neighbour's real
# speech, which would risk duplicating that neighbour's words) until it reaches a length Hamsa has been confirmed to answer (scripts/check_hamsa_synthetic.py
# --probe-lengths): first SHORT_STRETCH_FLOOR_MS; if a length-shaped failure (BISECT_CODES) happens even then, ONE further attempt pads to
# SHORT_STRETCH_RETRY_FLOOR_MS before the failure is treated as real. A failure that is not length-shaped (a rejected key, a bad request) is never retried
# wider: padding cannot fix that, and a provider that is down is not asked three more times for nothing. The segment's own reported start_ms/end_ms never
# change either way: only the audio of the REQUEST gets longer.
SHORT_STRETCH_MS = 1_500
SHORT_STRETCH_FLOOR_MS = 2_000
SHORT_STRETCH_RETRY_FLOOR_MS = 4_000

LANGUAGE_FOR_SESSION = {Language.AR: "ar", Language.EN: "en", Language.MIXED: None, Language.AUTO: None}


@dataclass(frozen=True)
class Transcription:
    """What a transcriber returns for one stretch: the text (possibly empty) and the language code it reports (``ar``, ``en`` or anything else)."""

    text: str
    language: Optional[str] = None


class SpeechSegmenter(Protocol):
    """Finds speech in audio that arrives in pieces. One per stream. Positions are milliseconds from the start of the recording."""

    def accept(self, pcm_s16le: bytes) -> Sequence[Tuple[int, int]]:
        """Take the next piece of audio; return the stretches of speech that ended during it (start_ms, end_ms), possibly none."""
        ...

    def flush(self) -> Sequence[Tuple[int, int]]:
        """The recording is over: return the stretch still open, if any."""
        ...


class SegmentTranscriber(Protocol):
    """Recognises one stretch of speech. Blocking and CPU-bound. ``language`` is ``ar``, ``en`` or None (detect it)."""

    @property
    def model_name(self) -> str:
        ...

    def transcribe(self, pcm_s16le: bytes, sample_rate_hz: int, language: Optional[str]) -> Transcription:
        ...


SegmenterFactory = Callable[[], SpeechSegmenter]


def duration_ms(byte_count: int) -> int:
    return byte_count * 1000 // MS_PER_BYTE_DENOMINATOR


def byte_offset(ms: int) -> int:
    return (ms * SAMPLE_RATE_HZ // 1000) * BYTES_PER_SAMPLE


def quietest_ms(audio: "bytes | bytearray", target_ms: int, window_ms: int, floor_ms: int, ceiling_ms: int) -> int:
    """The position, within ``window_ms`` of ``target_ms`` (and between ``floor_ms`` and ``ceiling_ms``), where the audio is quietest: a cut made there
    falls between words more often than a cut made at an equal distance. Frames of ``QUIET_FRAME_MS``; the first of equally quiet frames wins, so the result
    is the same every time. Returns ``target_ms`` when there is no audio to look at."""

    lo = max(floor_ms, target_ms - window_ms)
    hi = min(ceiling_ms, target_ms + window_ms)

    if hi - lo < QUIET_FRAME_MS:
        return min(max(target_ms, floor_ms), ceiling_ms)

    start, stop = byte_offset(lo), min(byte_offset(hi), len(audio))
    samples = array("h")
    samples.frombytes(bytes(audio[start:stop - ((stop - start) % BYTES_PER_SAMPLE)]))

    if sys.byteorder == "big":
        samples.byteswap()

    frame = QUIET_FRAME_MS * SAMPLE_RATE_HZ // 1000

    if len(samples) < frame:
        return min(max(target_ms, floor_ms), ceiling_ms)

    best_at, best = 0, None

    for at in range(0, len(samples) - frame + 1, frame // 2):
        energy = sum(v * v for v in samples[at:at + frame])

        if best is None or energy < best:
            best_at, best = at, energy

    return lo + (best_at + frame // 2) * 1000 // SAMPLE_RATE_HZ


def padded_with_silence(pcm: bytes, floor_ms: int) -> bytes:
    """``pcm`` with silence (zero samples, never audio read from elsewhere in the recording) appended AFTER it so the request is at least ``floor_ms``
    long. Silence carries no speech, so this cannot add a word or duplicate one from a neighbouring stretch: it only changes how long the REQUEST is and
    how much quiet follows the speech in it. The second half is deliberate, not just "more length": Hamsa's own documented realtime request carries
    ``isEosEnabled``/``eosThreshold``, i.e. it decides a turn is OVER from a stretch of quiet that follows the speech, so a short, isolated utterance
    that is not followed by enough quiet may simply never be told it has ended. Appending only after the audio also never shifts where the real speech
    itself sits in the request, so it cannot land a short word across a boundary it would not otherwise have met. ``floor_ms`` no bigger than the audio
    already has a length for returns ``pcm`` unchanged."""

    want = byte_offset(floor_ms) - len(pcm)

    return pcm + b"\x00" * want if want > 0 else pcm


def cut_points(audio: "bytes | bytearray", start_ms: int, end_ms: int, limit_ms: int) -> List[int]:
    """Where to cut a stretch longer than ``limit_ms`` so that every part is within the limit: about equal parts, each cut moved to the quietest moment
    near it. Returns the cut positions (empty when the stretch is within the limit)."""

    span = end_ms - start_ms

    if span <= limit_ms:
        return []

    parts = -(-span // max(int(limit_ms * SPLIT_SHARE), 1))
    window = max(int(limit_ms * SPLIT_WINDOW_SHARE), QUIET_FRAME_MS)
    cuts: List[int] = []
    previous = start_ms

    for i in range(1, parts):
        target = start_ms + span * i // parts
        cut = quietest_ms(audio, target, window, previous + MIN_SEGMENT_MS, end_ms - MIN_SEGMENT_MS)
        cut = min(max(cut, previous + MIN_SEGMENT_MS), end_ms - MIN_SEGMENT_MS)

        if cut <= previous:
            continue

        cuts.append(cut)
        previous = cut

    return cuts


def report_language(code: Optional[str], text: str) -> Optional[Language]:
    """Arabic or English as the transcriber reports it. Anything else is left unset: the voice service then reads the script of the text."""

    if code is None:
        return None

    short = code.strip().lower().strip("<|>").split("-")[0]

    if short == "ar":
        return Language.AR

    if short == "en":
        return Language.EN

    return None


def speaker_for(start_ms: int, end_ms: int, turns: Sequence[SpeakerTurn]) -> Tuple[Optional[str], List[Tuple[str, int]]]:
    """The one voice that clearly covers ``[start_ms, end_ms]``, and every voice's overlap in milliseconds (largest first).

    The label is None when no voice covers at least ``LABEL_COVERAGE`` of the stretch, or when a second voice covers more than
    ``AMBIGUOUS_OVERLAP_MS`` and ``AMBIGUOUS_SHARE`` of it. Nothing is guessed: the doctor assigns a stretch the audio does not settle."""

    length = max(end_ms - start_ms, 1)
    overlap: dict[str, int] = {}

    for turn in turns:
        covered = min(end_ms, turn.end_ms) - max(start_ms, turn.start_ms)

        if covered > 0:
            overlap[turn.label] = overlap.get(turn.label, 0) + covered

    ranked = sorted(overlap.items(), key=lambda item: (-item[1], item[0]))

    if not ranked or ranked[0][1] < LABEL_COVERAGE * length:
        return None, ranked

    if len(ranked) > 1 and ranked[1][1] > AMBIGUOUS_OVERLAP_MS and ranked[1][1] > AMBIGUOUS_SHARE * length:
        return None, ranked

    return ranked[0][0], ranked


def level_db(audio: bytes, start_ms: int, end_ms: int) -> float:
    """The RMS level of ``audio`` (16 kHz s16le) between two positions, in dBFS; -120 for silence or nothing."""

    a, b = start_ms * MS_PER_BYTE_DENOMINATOR // 1000 // 2 * 2, end_ms * MS_PER_BYTE_DENOMINATOR // 1000 // 2 * 2
    chunk = bytes(audio[a:b])

    if len(chunk) < 2:
        return -120.0

    count = len(chunk) // 2
    total = sum(v * v for v in struct.unpack(f"<{count}h", chunk[: count * 2]))
    rms = math.sqrt(total / count) / 32768.0

    return 20 * math.log10(rms) if rms > 0 else -120.0


def share_quiet_pieces(pieces: List[Tuple[int, int, Optional[str]]], level: Callable[[int, int], float],
                       quiet_db: float = QUIET_PIECE_DB) -> List[Tuple[int, int, Optional[str]]]:
    """The pieces of one shared stretch, with every piece at least ``quiet_db`` quieter than the stretch as a whole given back to its neighbours
    (see QUIET_PIECE_DB). The pieces still cover the whole stretch, in order, with no gap and no overlap: no audio is dropped."""

    if len(pieces) < 2:
        return pieces

    reference = level(pieces[0][0], pieces[-1][1])
    kept: List[List[object]] = [list(p) for p in pieces]
    index = 0

    while index < len(kept) and len(kept) > 1:
        a, b, _label = kept[index]

        if level(a, b) > reference - quiet_db:
            index += 1
            continue

        if index == 0:
            kept[1][0] = a                                         # a quiet start belongs to the speech that follows it
        elif index == len(kept) - 1:
            kept[index - 1][1] = b                                 # a quiet end belongs to the speech it ends
        else:
            middle = (a + b) // 2                                  # a pause between two voices is shared between them
            kept[index - 1][1] = middle
            kept[index + 1][0] = middle

        kept.pop(index)

    merged: List[Tuple[int, int, Optional[str]]] = []

    for a, b, label in kept:
        if merged and merged[-1][2] == label:
            merged[-1] = (merged[-1][0], b, label)
        else:
            merged.append((a, b, label))

    return merged


def recording_voices(turns: Sequence[SpeakerTurn]) -> set:
    """The labels holding at least ``RECORDING_VOICE_MS`` of the whole recording: its voices (see RECORDING_VOICE_MS)."""

    total: Dict[str, int] = {}

    for turn in turns:
        total[turn.label] = total.get(turn.label, 0) + turn.end_ms - turn.start_ms

    return {label for label, ms in total.items() if ms >= RECORDING_VOICE_MS}


def holds_another_voice(start_ms: int, end_ms: int, label: Optional[str], turns: Sequence[SpeakerTurn], voices: set) -> bool:
    """True when a voice of the recording other than ``label`` has a turn inside ``[start_ms, end_ms]`` of at least ``MIN_PIECE_MS``,
    or of at least ``EDGE_TURN_MS`` when that turn touches the start or the end of the stretch (see EDGE_TURN_MS)."""

    for turn in turns:
        if turn.label == label or turn.label not in voices:
            continue

        a, b = max(start_ms, turn.start_ms), min(end_ms, turn.end_ms)
        at_edge = a - start_ms < MIN_PIECE_MS or end_ms - b < MIN_PIECE_MS

        if b - a >= (EDGE_TURN_MS if at_edge else MIN_PIECE_MS):
            return True

    return False


def fold_uncertain_pieces(pieces: List[Tuple[int, int, Optional[str]]], voices: set,
                          sounds_like: Optional[Callable[[int, int], Dict[str, float]]],
                          quietest: Callable[[int, int], int]) -> List[Tuple[int, int, Optional[str]]]:
    """The pieces of one cut stretch, with every short piece of an UNCERTAIN label (see MINOR_PIECE_MS) that is not a voice change of its
    own given back to the voice(s) around it. ``sounds_like(a, b)`` is how close the audio around ``[a, b)`` sounds to each voice;
    ``quietest(a, b)`` the quietest moment inside ``[a, b)``. Without ``sounds_like`` or with fewer than two voices, nothing changes.
    The pieces still cover the whole stretch, in order, with no gap and no overlap: no audio is dropped."""

    if sounds_like is None or len(voices) < 2 or len(pieces) < 2:
        return pieces

    kept: List[List[object]] = [list(p) for p in pieces]
    index = 0

    while index < len(kept) and len(kept) > 1:
        a, b, label = kept[index]
        before = kept[index - 1][2] if index > 0 else None
        after = kept[index + 1][2] if index + 1 < len(kept) else None

        if label is None or label in voices or b - a >= MINOR_PIECE_MS:
            index += 1
            continue

        if before in voices and after in voices and before != after:              # the change between two voices
            cut = min(max(quietest(a, b), a), b)
            kept[index - 1][1] = cut
            kept[index + 1][0] = cut
            kept.pop(index)
            continue

        around = {side for side in (before, after) if side is not None}

        if len(around) == 1 and around <= voices:
            voice = next(iter(around))
            scores = {k: v for k, v in (sounds_like(a, b) or {}).items() if k in voices}
            others = [v for k, v in scores.items() if k != voice]

            if voice in scores and scores[voice] >= SAME_VOICE_SIMILARITY and others and scores[voice] - max(others) >= SAME_VOICE_MARGIN:
                if before == voice:
                    kept[index - 1][1] = b                                        # it stays in the line of the voice it sounds like
                else:
                    kept[index + 1][0] = a

                kept.pop(index)
                continue

        index += 1

    merged: List[Tuple[int, int, Optional[str]]] = []

    for a, b, label in kept:
        if merged and merged[-1][2] == label:
            merged[-1] = (merged[-1][0], b, label)
        else:
            merged.append((a, b, label))

    return merged


def pieces_at_voice_changes(start_ms: int, end_ms: int, turns: Sequence[SpeakerTurn]) -> List[Tuple[int, int, Optional[str]]]:
    """Cut a stretch of speech where the diarizer found the voice change. Returns (start, end, label) pieces that together cover the WHOLE stretch,
    one after the other with no gap and no overlap, so no speech is dropped. A part of the stretch no voice clearly covers becomes a piece with label
    None (the doctor assigns it). A piece shorter than ``MIN_PIECE_MS`` (about a third of a second: a boundary
    artefact, not a turn) is not kept on its own: it is absorbed by the piece before it, or after it for the first."""

    clipped: List[Tuple[int, int, str]] = []

    for turn in sorted(turns, key=lambda t: (t.start_ms, t.end_ms)):
        a, b = max(start_ms, turn.start_ms), min(end_ms, turn.end_ms)

        if clipped and a < clipped[-1][1]:
            a = clipped[-1][1]                                         # two voices overlap: the earlier keeps the shared time

        if b - a > 0:
            clipped.append((a, b, turn.label))

    if not clipped:
        return []

    pieces: List[Tuple[int, int, Optional[str]]] = []
    cursor = start_ms

    for a, b, label in clipped:
        gap = a - cursor

        if gap >= GAP_PIECE_MS:                                       # a stretch no voice covers is a piece of its own, with no label
            pieces.append((cursor, a, None))
        elif gap > 0 and pieces:                                      # a short gap is shared by the two pieces around it
            middle = (cursor + a) // 2
            pieces[-1] = (pieces[-1][0], middle, pieces[-1][2])
            a = middle
        elif gap > 0:
            a = start_ms

        pieces.append((a, b, label))
        cursor = b

    if end_ms - cursor >= GAP_PIECE_MS:
        pieces.append((cursor, end_ms, None))
    else:
        pieces[-1] = (pieces[-1][0], end_ms, pieces[-1][2])

    merged: List[Tuple[int, int, Optional[str]]] = []

    for a, b, label in pieces:
        if merged and merged[-1][2] == label:
            merged[-1] = (merged[-1][0], b, label)
        elif merged and b - a < MIN_PIECE_MS:
            merged[-1] = (merged[-1][0], b, merged[-1][2])
        else:
            merged.append((a, b, label))

    if len(merged) > 1 and merged[0][1] - merged[0][0] < MIN_PIECE_MS:
        merged[1] = (merged[0][0], merged[1][1], merged[1][2])
        merged.pop(0)

    return merged


Gate = Callable[[], List[str]]


class LocalSpeechToText:

    deployment = "local"

    def __init__(
        self,
        *,
        transcriber: SegmentTranscriber,
        segmenter_factory: SegmenterFactory,
        diarizer: Optional[DiarizationPort] = None,
        call_timeout_seconds: float = CALL_TIMEOUT_SECONDS,
        engine_label: Optional[str] = None,
        provider: str = "local_whisper",
        deployment: str = "local",
        lead_notes: Optional[Sequence[str]] = None,
        gate: Optional[Gate] = None,
        max_span_ms: Optional[int] = None,
        language_codes: Optional[Mapping[Language, Optional[str]]] = None,
    ) -> None:
        self._transcriber = transcriber
        # the code the transcriber is given for each session language (LANGUAGE_FOR_SESSION unless a transcriber asks for its own, as Deepgram does
        # to tell the code-switching mode from Auto). Only the code changes: the stretches, the cuts and the bytes of every request do not
        self._language_codes = dict(LANGUAGE_FOR_SESSION if language_codes is None else language_codes)
        self._segmenter_factory = segmenter_factory
        self._diarizer = diarizer
        self._engine_lock: Optional[asyncio.Lock] = None      # the engines are used by one stream at a time
        self._provider = provider
        self.deployment = deployment
        self._gate = gate
        self._max_span_ms = max_span_ms                        # a stretch longer than this is cut into parts before it is recognised
        self._cache: "OrderedDict[Tuple[str, str], Tuple[float, str, Optional[str]]]" = OrderedDict()
        notes = list(lead_notes) if lead_notes is not None else [
            "Recognised on this computer: no audio leaves it.",
            "Arabic and English. The language is detected per stretch of speech when the mode is Auto/Mixed, so Arabic and English in separate sentences "
            "are recognised in their own language; a switch inside one sentence is not reliably recognised.",
            "No Egyptian-dialect setting: Egyptian Arabic is recognised as Arabic by a model that is not specialised for the dialect. Check the text.",
            "No confidence score: every segment is reported as unknown confidence for the doctor to check.",
            "Segment times are the start and end of each stretch of speech found in the recording, not word times.",
        ]
        notes.append(
            f"Speakers are separated from the audio by {self._diarizer.info.name}: a segment is labelled only when one voice clearly covers it, "
            "otherwise it has no label. The labels are groups of similar-sounding voices, not roles; the doctor confirms who is who."
            if diarizer is not None else
            "No speaker separation is installed: every segment has no speaker label and the doctor assigns each one."
        )
        self.capabilities = SttCapabilities(
            languages=("ar", "en", "mixed", "auto"),
            diarization=diarizer is not None,
            confidence=False,
            timestamps="segment",
            partials=False,
            notes=tuple(notes),
            call_timeout_seconds=call_timeout_seconds,
        )
        self._label = engine_label

    @property
    def provider_name(self) -> str:
        return self._provider

    def closed_because(self) -> List[str]:
        """Why this recogniser cannot be used right now (empty when it can). Only the transcriber's own gate speaks here: a closed privacy gate."""

        return [] if self._gate is None else list(self._gate())

    @property
    def model_name(self) -> Optional[str]:
        return self._label or self._transcriber.model_name

    @property
    def synthetic(self) -> bool:
        return False

    @property
    def transcriber(self) -> SegmentTranscriber:
        return self._transcriber

    @property
    def diarizer_name(self) -> Optional[str]:
        return None if self._diarizer is None else self._diarizer.info.name

    @property
    def voice_model_name(self) -> Optional[str]:
        """The speaker model that can compare a doctor's enrolled voiceprint with the voices of a recording (Phase 1, items 3-4), or None
        when this recogniser cannot compare (no diarizer, or one without ``closest_to_reference``). A voiceprint is compared only when
        it was made by this same model."""

        if self._diarizer is None or not callable(getattr(self._diarizer, "closest_to_reference", None)):
            return None

        return self._diarizer.info.model

    # A retry of a recording must not ask the provider again for a stretch it has already answered: what it answered is kept in this process's memory,
    # keyed by the session and a fingerprint of that stretch's audio, until the transcription succeeds, the recording is discarded (``forget``), or two hours pass.

    def remembered(self, session_ref: str, digest: str) -> Optional[Tuple[str, Optional[str]]]:
        entry = self._cache.get((session_ref, digest))

        if entry is None:
            return None

        if time.monotonic() - entry[0] > CACHE_SECONDS:
            self._cache.pop((session_ref, digest), None)

            return None

        return entry[1], entry[2]

    def remember(self, session_ref: str, digest: str, text: str, code: Optional[str]) -> None:
        self._cache[(session_ref, digest)] = (time.monotonic(), text, code)
        self._cache.move_to_end((session_ref, digest))

        while len(self._cache) > CACHE_ENTRIES:
            self._cache.popitem(last=False)

    def forget(self, session_ref: str) -> None:
        """Drop everything kept for this session (its transcription succeeded, or its recording was discarded)."""

        for key in [k for k in self._cache if k[0] == session_ref]:
            self._cache.pop(key, None)

    def lock(self) -> asyncio.Lock:
        if self._engine_lock is None:
            self._engine_lock = asyncio.Lock()

        return self._engine_lock

    async def open_stream(self, config: StreamConfig) -> SttStream:
        problems = self.closed_because()

        if problems:
            raise SttUnavailable(problems[0])                 # nothing is recorded, segmented or sent anywhere

        if config.sample_rate_hz != SAMPLE_RATE_HZ or config.encoding != "pcm_s16le":
            raise SttUnavailable("Only 16 kHz mono signed 16-bit PCM audio is supported.")

        try:
            segmenter = self._segmenter_factory()
        except Exception:  # noqa: BLE001 - the library's own message is never shown
            raise SttUnavailable("The local speech engine could not be started.") from None

        language = self._language_codes.get(config.language)

        return _LocalStream(
            self, segmenter, language, wants_speakers=config.diarization and self._diarizer is not None, session_ref=config.session_ref,
            reference_embedding=config.reference_embedding, reference_model_name=config.reference_model_name,
        )


VOICE_EVIDENCE_SECONDS = 120.0              # automatic speaker resolution's measurement of every line: given up (no evidence) after this


class _LocalStream:

    def __init__(
        self, owner: LocalSpeechToText, segmenter: SpeechSegmenter, language: Optional[str], *, wants_speakers: bool, session_ref: str = "",
        reference_embedding: Optional[Tuple[float, ...]] = None, reference_model_name: Optional[str] = None,
    ) -> None:
        self._owner = owner
        self._session_ref = session_ref
        self._stats: Dict[str, int] = {"stretches_found": 0, "stretches_done": 0, "provider_calls": 0, "cache_hits": 0, "split_retries": 0, "empty_replies": 0,
                                        "short_stretch_widened": 0}
        self._stretch_no = 0
        self._segmenter = segmenter
        self._language = language
        self._wants_speakers = wants_speakers
        self._audio = bytearray()
        # each stretch of speech found: (start_ms, end_ms, audio bytes held when it was found, what was heard while the audio arrived). The last is
        # None in ONE PASS (nothing is recognised until finish) and, in two passes, when nothing was heard
        self._found: List[Tuple[int, int, int, Optional[Tuple[str, Optional[str]]]]] = []
        self._one_pass = False                     # see recognise_once_at_end
        self._step_seconds: Optional[float] = None
        self._heard_bytes: Optional[int] = None    # while a WHOLE stretch is recognised in one pass: the audio held when it was found
        self._held_view: Optional[memoryview] = None
        # Positions where a shared stretch was cut because the VOICE changed (fix 3): a request never reaches across one of these into the other
        # speaker's audio for its context -- that context is silence instead -- because the neighbour's last or first syllable in it was measured
        # to come back as a second, partial copy of the neighbour's word ("سيان" for the end of the doctor's "غثيان") under the wrong speaker.
        self._voice_cuts: set = set()
        self._last_seq = 0
        self._done = False
        # Phase 1, item 3 ("persistent doctor voice enrollment"): given together or not at all. Used only if the
        # diarizer in use also exposes closest_to_reference (see _match_reference) -- every other engine, and
        # every session with no reference loaded, behaves exactly as before this existed.
        self._reference_embedding = reference_embedding
        self._reference_model_name = reference_model_name
        self.reference_match: Optional[SttReferenceMatch] = None
        # Automatic speaker resolution: how each final line sounds (medscribe.ports.diarization.SegmentVoiceEvidence), measured once at the end while
        # the audio exists, in the order of the lines. Empty when the diarizer cannot measure it. It never changes a line, a time or a label.
        self.voice_evidence: List[SegmentVoiceEvidence] = []

    # ---- the port ---------------------------------------------------------------------------------------------------------------------

    def recognise_once_at_end(self, step_seconds: Optional[float] = None) -> None:
        """ONE PASS, for a recording that is complete before it is recognised (the consultation page's Transcribe): nothing is sent while the
        audio is handed over; at ``finish`` the speaker grouping runs first and each final piece is sent once (see the module text). Each step of
        ``finish`` (the speaker grouping, then each stretch) is held to ``step_seconds``, as each ``send`` was before. Asked before any audio;
        a stream that is not asked (the live path) recognises while the audio arrives, exactly as before."""

        if self._last_seq or self._done:
            raise SttFailure("stream_already_started")

        self._one_pass = True
        self._step_seconds = step_seconds

    def progress(self) -> Dict[str, int]:
        """Counts only (stretches found and recognised, requests made to the recogniser, answers reused, splits after a failure, empty answers, short
        stretches that needed extra context, audio held): what a page shows while a recording is being recognised. Never audio or text."""

        return {**self._stats, "audio_ms": duration_ms(len(self._audio))}

    async def send(self, chunk: AudioChunk) -> None:
        if self._done:
            raise SttFailure("stream_closed")

        data = chunk.data

        if not isinstance(data, (bytes, bytearray)) or not 0 < len(data) <= MAX_AUDIO_CHUNK_BYTES or len(data) % BYTES_PER_SAMPLE:
            raise SttFailure("bad_audio_chunk")

        if chunk.seq != self._last_seq + 1:
            raise SttFailure("chunk_out_of_order")

        if len(self._audio) + len(data) > MAX_RECORDING_BYTES:
            raise SttFailure("recording_too_long")

        self._last_seq = chunk.seq
        self._audio.extend(data)

        try:
            spans = await asyncio.to_thread(self._segmenter.accept, bytes(data))
        except Exception:  # noqa: BLE001
            raise SttFailure("vad_failed") from None

        if self._one_pass:
            self._keep(spans)
        else:
            await self._recognise(spans)

    async def poll(self) -> List[SttResult]:
        if self._done:
            raise SttFailure("stream_closed")

        return []                      # withheld: a speaker group is only known once the whole recording has been heard

    async def finish(self) -> List[SttResult]:
        if self._done:
            raise SttFailure("stream_closed")

        try:
            try:
                spans = await asyncio.to_thread(self._segmenter.flush)
            except Exception:  # noqa: BLE001
                raise SttFailure("vad_failed") from None

            if self._one_pass:
                self._keep(spans)
            else:
                await self._recognise(spans)

            return await self._results()
        finally:
            self._done = True
            self._audio = bytearray()
            self._found = []

    async def abort(self) -> None:
        self._done = True
        self._audio = bytearray()
        self._found = []

    # ---- recognition ------------------------------------------------------------------------------------------------------------------

    async def _transcribe(self, start_ms: int, end_ms: int, depth: int = 0) -> Optional[Tuple[str, Optional[str]]]:
        """Recognise the audio between two positions, with a little context on each side. None when there is nothing to recognise.

        A stretch longer than the recogniser's limit is cut into parts (each cut moved to the quietest moment near it, so a word is rarely split), and each part
        is recognised in turn, in order, so the text keeps the order of the recording."""

        if end_ms - start_ms < MIN_SEGMENT_MS:
            return None

        limit = self._owner._max_span_ms

        if limit is not None and end_ms - start_ms > limit:
            cuts = cut_points(self._held(), start_ms, end_ms, limit)

            if cuts:
                edges = [start_ms, *cuts, end_ms]
                texts: List[str] = []
                code: Optional[str] = None

                for a, b in zip(edges, edges[1:]):
                    heard = await self._transcribe(a, b, depth)

                    if heard is not None:
                        texts.append(heard[0])
                        code = code or heard[1]

                return (" ".join(texts), code) if texts else None

        return await self._leaf(start_ms, end_ms, depth)

    async def _leaf(self, start_ms: int, end_ms: int, depth: int) -> Optional[Tuple[str, Optional[str]]]:
        """One request to the recogniser, or two for a short stretch (see ``SHORT_STRETCH_MS``: the usual pad is widened, and widened further once more if
        that still fails in a length-shaped way). When the provider fails on a long-enough stretch in a way that depends on its length (a timeout while the
        reply was awaited, a refused size, a server error), the stretch is split in two at the quietest moment near its middle and each half is tried
        instead: a limit nobody documented is then found by the provider itself and not by guessing, and the failure that remains is reported with the
        length that failed."""

        short = end_ms - start_ms < SHORT_STRETCH_MS
        floors = (SHORT_STRETCH_FLOOR_MS, SHORT_STRETCH_RETRY_FLOOR_MS) if short else (0,)
        failure: Optional[SttFailure] = None

        for position, floor_ms in enumerate(floors):
            try:
                return await self._request(start_ms, end_ms, floor_ms)
            except SttFailure as error:
                failure = error

                if position + 1 < len(floors) and error.code in BISECT_CODES:   # a length-shaped failure: more context may be exactly what was missing
                    self._stats["short_stretch_widened"] += 1

                    continue

                break

        assert failure is not None

        if self._may_split(failure, start_ms, end_ms, depth):
            self._stats["split_retries"] += 1
            middle = quietest_ms(self._held(), (start_ms + end_ms) // 2, max((end_ms - start_ms) * 15 // 100, QUIET_FRAME_MS),
                                 start_ms + MIN_SEGMENT_MS, end_ms - MIN_SEGMENT_MS)
            texts: List[str] = []
            code: Optional[str] = None

            for a, b in ((start_ms, middle), (middle, end_ms)):
                part = await self._leaf(a, b, depth + 1)

                if part is not None:
                    texts.append(part[0])
                    code = code or part[1]

            return (" ".join(texts), code) if texts else None

        raise failure.add_detail(position_ms=start_ms, audio_ms=end_ms - start_ms, split_depth=depth, provider_calls=self._stats["provider_calls"])

    async def _request(self, start_ms: int, end_ms: int, floor_ms: int) -> Optional[Tuple[str, Optional[str]]]:
        """One attempt: the real audio of ``[start_ms, end_ms)`` with the usual ``PAD_MS`` of context on each side (clamped to the recording), padded with
        silence up to ``floor_ms`` if it is still shorter than that (see ``padded_with_silence`` — never a neighbour's real speech, so this cannot
        duplicate a word), or the cached answer for exactly those bytes. Raises ``SttFailure`` on a provider failure (never caught here) and returns
        ``None`` for silence or an empty answer (never kept: a retry asks again, since an empty answer may be the provider's own failure to hear, not a
        true silence)."""

        held = len(self._audio) if self._heard_bytes is None else min(self._heard_bytes, len(self._audio))
        lo = max(byte_offset(start_ms - PAD_MS), 0)
        hi = min(byte_offset(end_ms + PAD_MS), held)
        pcm = bytes(self._audio[lo:hi])

        if start_ms in self._voice_cuts or end_ms in self._voice_cuts:       # the context on a side where another voice begins is silence, not that voice
            own = bytes(self._audio[byte_offset(start_ms) if start_ms in self._voice_cuts else lo:byte_offset(end_ms) if end_ms in self._voice_cuts else hi])
            before = byte_offset(start_ms) - lo if start_ms in self._voice_cuts else 0
            after = hi - byte_offset(end_ms) if end_ms in self._voice_cuts else 0
            pcm = b"\x00" * before + own + b"\x00" * after

        if floor_ms:
            pcm = padded_with_silence(pcm, floor_ms)

        if not pcm:
            return None

        owner = self._owner
        digest = hashlib.sha256(pcm + repr(self._language).encode("ascii")).hexdigest()
        known = owner.remembered(self._session_ref, digest)

        if known is not None:
            self._stats["cache_hits"] += 1

            return (known[0], known[1]) if known[0] else None

        async with owner.lock():
            self._stats["provider_calls"] += 1

            try:
                transcriber = owner.transcriber
                ask = getattr(transcriber, "transcribe_async", None)

                if ask is not None:                                    # a network recogniser: awaited, never run on a thread
                    heard = await ask(pcm, SAMPLE_RATE_HZ, self._language)
                else:
                    heard = await asyncio.to_thread(transcriber.transcribe, pcm, SAMPLE_RATE_HZ, self._language)
            except asyncio.CancelledError:
                raise
            except SttUnavailable:
                raise
            except SttFailure:
                raise
            except Exception:  # noqa: BLE001 - the engine's own message may contain a path or text; only a code leaves
                raise SttFailure("recognition_failed") from None

        text = heard.text.strip()

        if not text:                                                  # an empty answer is NOT kept: a retry asks again (an empty answer may be the provider's failure to hear)
            self._stats["empty_replies"] += 1

            return None

        owner.remember(self._session_ref, digest, text, heard.language)

        return text, heard.language

    def _may_split(self, failure: SttFailure, start_ms: int, end_ms: int, depth: int) -> bool:
        if failure.code not in BISECT_CODES or depth >= BISECT_DEPTH or self._stats["split_retries"] >= BISECT_BUDGET or end_ms - start_ms < BISECT_MIN_MS:
            return False

        stage = failure.detail.get("stage")

        if stage in ("connect", "greeting"):                          # it never got as far as the audio: a shorter stretch cannot help
            return False

        return not (failure.code == "stt_unreachable" and stage is None)

    def _held(self) -> "bytes | bytearray | memoryview":
        """The audio a recognition may look at: in one pass, while a WHOLE stretch is recognised, only the audio held when it was found (so its
        context, its cuts at quiet moments and a halving after a failure are exactly what they were when it was recognised as the audio arrived)."""

        return self._audio if self._held_view is None else self._held_view

    async def _recognise(self, spans: Sequence[Tuple[int, int]]) -> None:
        """Two passes (the live path): each stretch is recognised whole as soon as it is found, as before."""

        for start_ms, end_ms in spans:
            self._stretch_no += 1
            self._stats["stretches_found"] = self._stretch_no
            held = len(self._audio)

            try:
                heard = await self._transcribe(start_ms, end_ms)
            except SttFailure as error:
                raise error.add_detail(stretch_no=self._stretch_no)

            self._stats["stretches_done"] += 1
            self._found.append((start_ms, end_ms, held, heard))

    def _keep(self, spans: Sequence[Tuple[int, int]]) -> None:
        """One pass: remembers each stretch of speech found, with how much audio was held when it was found. Nothing is sent here."""

        for start_ms, end_ms in spans:
            self._stretch_no += 1
            self._stats["stretches_found"] = self._stretch_no
            self._found.append((start_ms, end_ms, len(self._audio), None))

    async def _step(self, coro):
        """One step of a one-pass ``finish``, held to the per-step wait (a stalled step raises TimeoutError, as a stalled ``send`` did)."""

        if self._step_seconds is None:
            return await coro

        return await asyncio.wait_for(coro, timeout=self._step_seconds)

    async def _whole(self, number: int, start_ms: int, end_ms: int, heard_bytes: int) -> Optional[Tuple[str, Optional[str]]]:
        """One stretch recognised WHOLE in one pass, with the same bytes as when it was recognised while the audio arrived."""

        self._heard_bytes = heard_bytes
        base = memoryview(self._audio)
        self._held_view = base[:min(heard_bytes, len(self._audio))]

        try:
            return await self._transcribe(start_ms, end_ms)
        except SttFailure as error:
            raise error.add_detail(stretch_no=number)
        finally:
            self._heard_bytes = None
            self._held_view.release()
            self._held_view = None
            base.release()

    async def _pieces(self, number: int, pieces: List[Tuple[int, int, Optional[str]]], out: list) -> None:
        self._voice_cuts.update(b for _a, b, _label in pieces[:-1])

        for a, b, piece_label in pieces:
            try:
                heard = await self._transcribe(a, b)
            except SttFailure as error:
                if self._one_pass:
                    raise error.add_detail(stretch_no=number)

                raise

            if heard is not None:
                out.append((a, b, heard[0], heard[1], piece_label))

    async def _turns(self) -> Tuple[Optional[Sequence[SpeakerTurn]], bool]:
        """(turns, failed). Turns are None when no separation was wanted, was not possible, or failed (failed is then True only for a failure)."""

        diarizer = self._owner._diarizer

        if not self._wants_speakers or diarizer is None or duration_ms(len(self._audio)) < MIN_DIARIZED_MS:
            return None, False

        try:
            turns = await asyncio.to_thread(diarizer.diarize, bytes(self._audio), SAMPLE_RATE_HZ)
        except DiarizationFailure:
            return None, True
        except Exception:  # noqa: BLE001
            return None, True

        turns = list(turns)
        await self._match_reference(diarizer, turns)

        return turns, False

    async def _match_reference(self, diarizer: DiarizationPort, turns: List[SpeakerTurn]) -> None:
        """Phase 1, item 3: compare these diarized turns to the doctor's own enrolled voiceprint, if one was given
        for this stream AND the diarizer in use can make the comparison. Purely additive and best-effort: a
        missing capability, a model mismatch, or any failure here simply leaves reference_match unset -- it never
        raises, and it never changes a single thing about the turns themselves or the rest of this stream."""

        if self._reference_embedding is None or self.reference_match is not None or not turns:
            return

        matcher = getattr(diarizer, "closest_to_reference", None)

        if matcher is None or diarizer.info.model != self._reference_model_name:
            return  # no such capability, or a different model than the one that made this embedding: never compared

        try:
            label, similarity, margin = await asyncio.to_thread(matcher, bytes(self._audio), SAMPLE_RATE_HZ, turns, self._reference_embedding)
        except Exception:  # noqa: BLE001 - a broken comparison must never break the actual transcription
            return

        self.reference_match = SttReferenceMatch(
            matched=label is not None, label=label, similarity=similarity, margin=margin, model_name=self._reference_model_name,
        )

    async def _sounds_like(self, turns: Sequence[SpeakerTurn], pieces: List[Tuple[int, int, Optional[str]]],
                           voices: set) -> Optional[Callable[[int, int], Dict[str, float]]]:
        """How close the audio around each short uncertain piece sounds to each voice (fix 5), from the diarizer's own speaker model;
        None when the diarizer cannot compare, there is nothing to compare, or the comparison fails (then no piece is folded)."""

        compare = getattr(self._owner._diarizer, "voice_similarities", None)
        spans = [(a, b) for a, b, label in pieces if label is not None and label not in voices and b - a < MINOR_PIECE_MS]

        if compare is None or not spans or len(voices) < 2:
            return None

        try:
            scores = await asyncio.to_thread(compare, bytes(self._audio), SAMPLE_RATE_HZ, list(turns), spans)
        except Exception:  # noqa: BLE001 - a failed comparison only means nothing is folded
            return None

        found = dict(zip(spans, scores))

        return lambda a, b: found.get((a, b)) or {}

    async def _results(self) -> List[SttResult]:
        turns, failed = await (self._step(self._turns()) if self._one_pass else self._turns())
        out: List[Tuple[int, int, str, Optional[str], Optional[str]]] = []     # start, end, text, language code, speaker label
        voices = recording_voices(turns) if turns is not None else set()
        whole: List[Tuple[int, int, int, int, Optional[str], Optional[Tuple[str, Optional[str]]]]] = []   # no., start, end, held, label, heard
        cut: List[Tuple[int, List[Tuple[int, int, Optional[str]]]]] = []

        # every stretch is decided the same way in both modes (speaker_for, fix 5's holds_another_voice, fix 3's share_quiet_pieces, fix 5's
        # fold_uncertain_pieces): none of these looks at a recognised text
        for number, (start_ms, end_ms, held, heard) in enumerate(self._found, start=1):
            if self._one_pass:
                if end_ms - start_ms < MIN_SEGMENT_MS:                   # never recognised, so never a line and never cut (as in two passes)
                    self._stats["stretches_done"] += 1
                    continue
            elif heard is None:                                          # two passes: nothing was heard in it, so no line (as before)
                continue

            if turns is None:
                whole.append((number, start_ms, end_ms, held, None, heard))
                continue

            label, ranked = speaker_for(start_ms, end_ms, turns)

            if (label is not None and not holds_another_voice(start_ms, end_ms, label, turns, voices)) or len(ranked) < 2:
                whole.append((number, start_ms, end_ms, held, label, heard))
                continue

            # two voices share this stretch: cut it where the voice changes and recognise each piece, instead of attributing words to the wrong person
            found_pieces = pieces_at_voice_changes(start_ms, end_ms, turns)
            pieces = share_quiet_pieces(found_pieces, lambda a, b: level_db(self._audio, a, b))
            pieces = fold_uncertain_pieces(pieces, voices, await self._sounds_like(turns, pieces, voices),
                                           lambda a, b: quietest_ms(self._audio, (a + b) // 2, (b - a) // 2, a, b))

            if len(pieces) < 2:
                # one piece left only because the "other voice" was a pause: the stretch is that voice's speech; otherwise, as before, no voice settles it
                whole.append((number, start_ms, end_ms, held, pieces[0][2] if pieces and len(found_pieces) >= 2 else None, heard))
                continue

            cut.append((number, pieces))

        # a WHOLE stretch: in two passes its text was heard while the audio arrived; in one pass it is recognised now, once, in the order of the
        # recording, with the bytes it had then (no voice cut is known yet, as then)
        for number, start_ms, end_ms, held, label, heard in whole:
            if self._one_pass:
                heard = await self._step(self._whole(number, start_ms, end_ms, held))
                self._stats["stretches_done"] += 1

            if heard is not None:
                out.append((start_ms, end_ms, heard[0], heard[1], label))

        # the pieces of each cut stretch, in order, with silence (not the other voice) as their context at a cut (fix 4). In one pass the whole
        # stretch was never sent: its text would only have been thrown away
        for number, pieces in cut:
            if self._one_pass:
                await self._step(self._pieces(number, pieces, out))
                self._stats["stretches_done"] += 1
            else:
                await self._pieces(number, pieces, out)

        out.sort(key=lambda item: (item[0], item[1]))
        results: List[SttResult] = []

        for index, (start_ms, end_ms, text, code, label) in enumerate(out, start=1):
            text = text[:MAX_TEXT_CHARS]
            results.append(SttResult(
                is_final=True,
                text=text,
                start_ms=start_ms,
                end_ms=max(end_ms, start_ms),
                confidence=None,
                speaker_label=label,
                language=report_language(code, text),
                result_id=f"{self._owner.provider_name}:{index}" + (":undiarized" if failed else ""),
            ))

        if turns and results:
            self.voice_evidence = await self._measure_voices(turns, voices, [(r.start_ms, r.end_ms) for r in results])

        return results

    async def _measure_voices(self, turns: Sequence[SpeakerTurn], voices: set, spans: List[Tuple[int, int]]) -> List[SegmentVoiceEvidence]:
        """Automatic speaker resolution: the acoustic evidence of each final line, from the diarizer's own speaker model, after every line is decided
        (so it cannot move a boundary). The doctor's voice is the label the enrolled reference identified, and only when the reference was made with
        the diarizer's own model. Best effort: ``[]`` when it cannot be measured; it never fails the transcription."""

        diarizer = self._owner._diarizer
        measure = getattr(diarizer, "segment_voice_evidence", None)

        if measure is None:
            return []

        match = self.reference_match
        same_model = self._reference_embedding is not None and diarizer.info.model == self._reference_model_name
        doctor_label = match.label if match is not None and match.matched and same_model else None

        try:
            found = await asyncio.wait_for(asyncio.to_thread(measure, bytes(self._audio), SAMPLE_RATE_HZ, list(turns), spans, voices=sorted(voices),
                                                             doctor_label=doctor_label, reference=self._reference_embedding if same_model else None),
                                           timeout=VOICE_EVIDENCE_SECONDS)
        except Exception:  # noqa: BLE001 - no evidence (a failure, or longer than its own limit), never a failed transcription
            return []

        return list(found) if len(found) == len(spans) else []
