"""ElevenLabs Scribe v2 (or Scribe v2 Medical) as the recogniser of ONE piece of speech, in the SAME pipeline as Hamsa and Deepgram.

``medscribe_live.elevenlabs_pipeline`` puts it behind the segmenting adapter (``medscribe.adapters.local_stt``), so the speech finding (Silero), the local
speaker grouping (Sherpa), the doctor's enrolled-voice match, the cuts where the voice changes (fix 4, fix 5), the context, the silence padding and the
one-pass recognition are exactly those used with Hamsa and Deepgram: the three providers are compared on byte-identical pieces of audio. This is the
"pieces" route of ElevenLabs. The "whole" route of ``medscribe.adapters.elevenlabs_stt`` (the whole recording in one request, ElevenLabs' own speaker
groups) is unchanged and stays available.

Each piece is one documented batch request: ``POST https://api.elevenlabs.io/v1/speech-to-text``, ``multipart/form-data`` with the WAV as ``file`` and:

* ``model_id``: ``scribe_v2`` or ``scribe_v2_medical`` (Scribe v2 Medical, the clinical model, same price and API as Scribe v2);
* ``language_code``: ``ar`` or ``en`` when the consultation is in one language; NOT SENT for "Egyptian Arabic + English (Code-Switching)" (and Auto), so
  ElevenLabs detects the language itself and nothing forces Arabic-only or English-only text;
* ``diarize=false``: ElevenLabs' speaker labels are never asked for and never used (the speaker attribution stays the local one);
* ``tag_audio_events=false`` and ``timestamps_granularity=word``;
* ``keyterms``: optional medical keyterms (``medscribe.adapters.medical_keyterms``), one form field per term. None unless the server chooses a set.

What the reply is used for: its ``text``, exactly as ElevenLabs wrote it (no word is added, replaced, corrected or translated here, a keyterm included). The
segment's times are the piece's own bounds found on this computer (the internal transcript has segment times, not word times); the word times ElevenLabs
returns are relative to the piece and are kept by the comparison script (``scripts/compare_stt_providers.py``) for audit, never used to move a boundary.

The privacy gate is ElevenLabs' own (``medscribe.adapters.elevenlabs_stt.CONTRACT_VERIFIED_IN_WRITING``, False) with its own demo authorization. No
address, credential or network code is held here: those belong to the transport (``medscribe_live.elevenlabs_transport``). THIS CODE HAS NOT BEEN RUN
AGAINST THE LIVE SERVICE: every test uses a fake transport and synthetic audio.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Tuple, Union

from medscribe.adapters.elevenlabs_stt import (
    MAX_ATTEMPTS,
    STATUS_CODES,
    TRANSIENT_STATUSES,
    ElevenLabsSettings,
    ElevenLabsTransport,
    Sleep,
    gate_problems,
    wav_from_pcm,
)
from medscribe.adapters.medical_keyterms import VocabularyError, check_keyterms
from medscribe.ports.speech_to_text import SttFailure, SttUnavailable

MODELS = ("scribe_v2", "scribe_v2_medical")
DEFAULT_MODEL = "scribe_v2"
SAMPLE_RATE_HZ = 16_000
BYTES_PER_SAMPLE = 2
SEGMENT_MAX_MS = 10_000                  # the same longest piece as with Hamsa and Deepgram, so the three are compared on the same pieces
MAX_TEXT_CHARS = 8_000
NOTES = (
    "The words are recognised by ElevenLabs (an EXTERNAL provider, Scribe v2): each piece of speech is sent to it on its own, the same pieces as with any "
    "recogniser of this pipeline. Use synthetic or fictional audio only until external audio processing has been authorised and the data-processing terms "
    "and consent basis are verified.",
    "Egyptian Arabic or English is named when the consultation is in one language; the Egyptian Arabic + English (Code-Switching) mode sends no language, "
    "so the provider detects it. Egyptian Arabic and English words inside Arabic speech are UNTESTED against the live service. Check the text.",
    "No confidence score: every segment is reported as unknown confidence for the doctor to check.",
    "Speakers are grouped on this computer by the local speaker model: the provider's own speaker labels are not asked for and not used.",
)

Fields = Dict[str, Union[str, Tuple[str, ...]]]


@dataclass(frozen=True)
class ElevenLabsPieceOptions:
    model: str = DEFAULT_MODEL
    keyterms: Tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.model not in MODELS:
            raise ValueError(f"model is one of {', '.join(MODELS)}")

        try:
            terms = check_keyterms(self.keyterms)
        except VocabularyError as error:
            raise ValueError(str(error)) from None

        object.__setattr__(self, "keyterms", terms)

    @property
    def label(self) -> str:
        """The model name recorded with every segment: the model, and a fingerprint of the keyterms when there are any."""

        if not self.keyterms:
            return self.model

        return f"{self.model}.kt-" + hashlib.sha256("\n".join(self.keyterms).encode("utf-8")).hexdigest()[:8]


def piece_fields(language: Optional[str], options: ElevenLabsPieceOptions) -> Fields:
    """The form fields of one piece. ``language`` is what the segmenting adapter passes: ``ar``, ``en`` or None (code-switching and Auto: no
    ``language_code`` at all). A tuple value is one form field per item."""

    fields: Fields = {"model_id": options.model, "diarize": "false", "tag_audio_events": "false", "timestamps_granularity": "word"}

    if language in ("ar", "en"):
        fields["language_code"] = language

    if options.keyterms:
        fields["keyterms"] = options.keyterms

    return fields


def text_of(body: Mapping[str, Any]) -> str:
    """The reply's ``text`` as written (outer spaces trimmed); from its words when there is no ``text``. A reply with neither is not an answer."""

    text = body.get("text")

    if isinstance(text, str):
        return text.strip()[:MAX_TEXT_CHARS]

    words = body.get("words")

    if not isinstance(words, list):
        raise SttFailure("stt_bad_response")

    pieces = [w.get("text") for w in words if isinstance(w, Mapping) and w.get("type", "word") in ("word", "spacing") and isinstance(w.get("text"), str)]

    return re.sub(r"\s+", " ", "".join(pieces)).strip()[:MAX_TEXT_CHARS]


def words_of(body: Mapping[str, Any]) -> List[Tuple[float, float, str]]:
    """The reply's words with their own times in seconds, relative to the piece sent (with its context and any silence padding): for audit only."""

    out: List[Tuple[float, float, str]] = []

    for w in body.get("words") or []:
        if isinstance(w, Mapping) and w.get("type", "word") == "word" and isinstance(w.get("text"), str):
            start, end = w.get("start"), w.get("end")

            if isinstance(start, (int, float)) and isinstance(end, (int, float)):
                out.append((float(start), float(end), w["text"]))

    return out


async def transcribe_with_retries(transport: ElevenLabsTransport, wav: bytes, fields: Mapping[str, Any], sleep: Sleep) -> Mapping[str, Any]:
    """One request, repeated after a rate limit, a server error or a timeout (``MAX_ATTEMPTS`` tries, a growing pause). Anything else, or the last failure,
    is an ``SttFailure`` with a short code and a few numbers: never any text, audio or key."""

    failure = "stt_failure"
    status: Optional[int] = None
    attempts = 0

    def failed(code: str) -> SttFailure:
        seen = getattr(transport, "last_attempt", None)
        extra = dict(seen) if isinstance(seen, Mapping) else {}

        return SttFailure(code, detail={**extra, "attempts": attempts, "last_status": status, "request_bytes": len(wav)})

    for attempt in range(MAX_ATTEMPTS):
        if attempt:
            await sleep(0.5 * (2 ** (attempt - 1)))

        attempts += 1

        try:
            reply = await transport.transcribe(wav, fields)
        except asyncio.CancelledError:
            raise
        except TimeoutError:
            failure, status = "stt_timeout", None
            continue
        except (ConnectionError, OSError):
            failure, status = "stt_unreachable", None
            continue

        status = reply.status

        if reply.status == 200:
            if not isinstance(reply.body, Mapping):
                raise failed("stt_bad_response")

            return reply.body

        failure = STATUS_CODES.get(reply.status, "stt_provider_error")

        if reply.status not in TRANSIENT_STATUSES:
            raise failed(failure)

    raise failed(failure)


@dataclass(frozen=True)
class ElevenLabsPieceTranscription:
    text: str
    language: Optional[str] = None


class ElevenLabsSegmentTranscriber:
    """Recognises ONE piece of speech with ElevenLabs. The segmenting adapter asks its gate before it opens any stream; it also refuses on its own."""

    max_span_ms = SEGMENT_MAX_MS

    def __init__(self, settings: ElevenLabsSettings = ElevenLabsSettings(), *, transport: Optional[ElevenLabsTransport] = None,
                 options: ElevenLabsPieceOptions = ElevenLabsPieceOptions(), sleep: Sleep = asyncio.sleep) -> None:
        self._settings = settings
        self._transport = transport
        self._options = options
        self._sleep = sleep

    @property
    def model_name(self) -> str:
        return self._options.label

    @property
    def options(self) -> ElevenLabsPieceOptions:
        return self._options

    def closed_because(self) -> List[str]:
        return gate_problems(self._settings, self._transport)

    async def transcribe_async(self, pcm_s16le: bytes, sample_rate_hz: int, language: Optional[str]) -> ElevenLabsPieceTranscription:
        problems = self.closed_because()

        if problems:
            raise SttUnavailable(problems[0])

        if sample_rate_hz != SAMPLE_RATE_HZ or len(pcm_s16le) % BYTES_PER_SAMPLE:
            raise SttFailure("bad_audio_chunk")

        assert self._transport is not None
        body = await transcribe_with_retries(self._transport, wav_from_pcm(pcm_s16le), piece_fields(language, self._options), self._sleep)

        return ElevenLabsPieceTranscription(text=text_of(body), language=language if language in ("ar", "en") else None)
