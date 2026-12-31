"""The Deepgram speech-to-text adapter for ONE stretch of speech. It is CLOSED: it sends nothing anywhere until a reviewed code change opens it, or until the
person who starts the server takes the narrow graduation-demo route (fictional consultations only).

What it is. Deepgram's pre-recorded route (``POST https://api.deepgram.com/v1/listen``) takes the audio itself in the request body (no public URL) and answers
with JSON: ``results.channels[0].alternatives[0].transcript``. Nova-3 has Arabic with dialect codes (``ar`` and ``ar-EG``, ``ar-SA`` ... since January 2026) and
English. This module is the Deepgram counterpart of ``HamsaSegmentTranscriber``: ``medscribe_live.deepgram_pipeline`` puts it behind the SAME segmenting adapter
(``medscribe.adapters.local_stt``), so the speech finding, the speaker grouping, the cuts where the voice changes (fix 4, fix 5), the context, the silence
padding and the one-pass recognition are exactly those used with Hamsa: the two providers can be compared on identical pieces of audio. Deepgram's own
diarization and word times are NOT used here (the doctor's validated speaker attribution stays the local one).

Every request carries ``mip_opt_out=true`` (Deepgram's Model Improvement Program: an opted-out request is kept only for as long as it takes to process it,
per Deepgram's documentation) -- that is Deepgram's statement, not a verified agreement, and it is one of the items of ``REQUIRED_BEFORE_LIVE_USE``.

What it does not hold. No address, no credential, no header and no network code: those belong to the ``transport`` it is given (the live one is
``medscribe_live.deepgram_transport``, which obtains the key through a function at the moment of a request). It reads no setting from the machine, writes no
file and keeps no audio or text after a result has been returned. THIS CODE HAS NOT BEEN RUN AGAINST THE LIVE SERVICE: every test uses a fake transport and
synthetic audio.

Why it is closed. Three things hold at once before it will send: the settings say it is enabled and its contract verified, the module constant
``CONTRACT_VERIFIED_IN_WRITING`` is True (or the narrow ``graduation_demo`` route is on), and a transport was supplied. The constant is False in this repository.
It is NOT the Hamsa or the ElevenLabs gate: each provider is a different data processor with its own terms, so each has its own.

Two ways to send Arabic (``DeepgramOptions.mixed``), chosen by the session's consultation language:

* "Egyptian Arabic" (and Auto): ``language=ar-EG`` (``DeepgramOptions.arabic``): the baseline, unchanged;
* "Egyptian Arabic + English (Code-Switching)" (the session language ``mixed``): ``language=multi`` with ``language_hint=ar`` and ``language_hint=en``
  (Nova-3 multilingual, which transcribes speech that switches language inside a sentence; the hints bias detection without restricting it, and they are
  the base codes ``ar`` and ``en``, not ``ar-EG``). With ``mixed="arabic"`` the code-switching mode is sent as the baseline instead (for a comparison).

Medical keyterms (``DeepgramOptions.keyterms``, chosen from ``medscribe.adapters.medical_keyterms``) go with the code-switching and the English requests
as the documented Nova-3 ``keyterm`` parameter, repeated once per term (never the legacy ``keywords`` parameter, never a weight). They are NOT sent with the
Arabic baseline, so that baseline stays exactly what it was. Nothing chooses them by default.

What the reply is used for: the text of the stretch, and nothing else. The text is kept exactly as Deepgram wrote it (no word is added, replaced or corrected
here, a keyterm included: a term that was not spoken is never put into the text by this code). No confidence is claimed (Deepgram's alternative confidence is not calibrated for
this use and is left for a later, measured decision), no speaker and no word time: the segment's times are the bounds of the stretch found on this computer.
"""

from __future__ import annotations

import asyncio
import re
import struct
from dataclasses import dataclass, field
import hashlib
from typing import Any, Awaitable, Callable, Dict, List, Mapping, Optional, Protocol, Tuple, Union

from medscribe.adapters.medical_keyterms import VocabularyError, check_keyterms
from medscribe.domain.enums import Language
from medscribe.ports.speech_to_text import SttFailure, SttUnavailable

# False in this repository. Opening this adapter for real patient recordings is a reviewed change to this line, after REQUIRED_BEFORE_LIVE_USE is verified in writing.
CONTRACT_VERIFIED_IN_WRITING = False

REQUIRED_BEFORE_LIVE_USE = (
    "the contracting legal entity and country of the Deepgram account, and which plan it is (the key in use may be shared with another project of the backend)",
    "the data processing agreement: residency, retention of audio and transcripts, sub-processors, deletion on request; and a BAA or equivalent where required",
    "a written statement that audio and transcripts of requests sent with mip_opt_out=true are not stored beyond processing and never used to train or improve any model",
    "written authorization from the hospital to send consultation audio to the provider, and the patient-consent basis for it",
    "how Nova-3 handles Egyptian Arabic medical speech and English words inside Arabic sentences, measured on this project's own synthetic recordings",
    "a security review of the transport (TLS, key handling, network egress allow-list)",
    "a test account with synthetic audio, to verify every item above before any real consultation is recorded",
)

DEFAULT_MODEL = "nova-3"
DEFAULT_ARABIC = "ar-EG"                 # Nova-3's Egyptian Arabic, as the project's phone gateway uses it
SAMPLE_RATE_HZ = 16_000
BYTES_PER_SAMPLE = 2
MAX_ATTEMPTS = 3
TRANSIENT_STATUSES = frozenset({429, 500, 502, 503, 504})
STATUS_CODES = {400: "stt_bad_request", 401: "stt_auth_failed", 402: "stt_account_blocked", 403: "stt_auth_failed", 413: "stt_payload_rejected",
                429: "stt_rate_limited"}
MAX_TEXT_CHARS = 8_000
SEGMENT_MAX_MS = 10_000                  # the same longest piece as with Hamsa, so the two are compared on the same pieces
ARABIC_CODE = re.compile(r"^ar(-[A-Z]{2})?$")
HINT_CODE = re.compile(r"^[a-z]{2,3}$")          # the multilingual hints are base codes (ar, en): a regional code is not a hint
MIXED_MODES = ("multi", "arabic")
CODE_SWITCHING_HINTS = ("ar", "en")
# The code each session language is given to this transcriber (medscribe.adapters.local_stt passes it on): "mixed" is its own code here, so the
# code-switching mode can be told from Auto. Auto stays the baseline Arabic, as before.
LANGUAGE_CODES = {Language.AR: "ar", Language.EN: "en", Language.MIXED: "mixed", Language.AUTO: None}
MODEL_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{0,31}$")    # 32 at most: with a keyterm fingerprint and the demo label it still fits the 60 of a provenance
NOTES = (
    "The words are recognised by Deepgram (an EXTERNAL provider, model Nova-3): each piece of speech is sent to it on its own, the same pieces as with any recogniser of this pipeline. "
    "Use synthetic or fictional audio only until external audio processing has been authorised and the data-processing terms and consent basis are verified.",
    "Every request is sent with mip_opt_out=true (Deepgram's documented opt-out of its model improvement program).",
    "The Egyptian Arabic mode is sent with the Egyptian Arabic code (ar-EG) unless the server is told otherwise. The Egyptian Arabic + English "
    "(Code-Switching) mode is sent to Nova-3 multilingual (language=multi, hints ar and en) unless the server sends it as Arabic. English words inside "
    "Arabic speech are UNTESTED against the live service. Check the text.",
    "No confidence score: every segment is reported as unknown confidence for the doctor to check.",
    "Speakers are grouped on this computer by the local speaker model: Deepgram's own speaker labels and word times are not used.",
)


@dataclass(frozen=True)
class DeepgramSettings:
    """Deliberately holds no endpoint and no credential.

    ``graduation_demo`` is the one narrow route: fictional consultations spoken or uploaded by consenting team members. It is set only by
    ``scripts/serve_clinical_ai.py --graduation-demo`` when the person who starts the server has authorized it for Deepgram
    (``CLINICAL_NOTES_DEEPGRAM_DEMO_AUTHORIZED=yes``); the page then needs that person's attestation before anything is sent (``medscribe_demo/demo_tier.py``).
    It does NOT open the privacy gate for real patient recordings: that stays ``CONTRACT_VERIFIED_IN_WRITING``."""

    enabled: bool = False
    contract_verified: bool = False
    graduation_demo: bool = False


@dataclass(frozen=True)
class DeepgramOptions:
    """What the documented interface lets the server choose."""

    model: str = DEFAULT_MODEL
    arabic: str = DEFAULT_ARABIC
    smart_format: bool = True             # as the phone gateway: numbers, dates and punctuation formatted by the provider
    mixed: str = "multi"                  # the code-switching mode: Nova-3 multilingual ("multi"), or sent as the Arabic baseline ("arabic")
    language_hints: Tuple[str, ...] = CODE_SWITCHING_HINTS
    keyterms: Tuple[str, ...] = ()        # medical keyterms for the code-switching and English requests (none by default)

    def __post_init__(self) -> None:
        if not MODEL_NAME.match(self.model):
            raise ValueError("model is a short lower-case name, such as nova-3")

        if not ARABIC_CODE.match(self.arabic):
            raise ValueError("arabic is ar or ar-XX (for example ar-EG)")

        if self.mixed not in MIXED_MODES:
            raise ValueError("mixed is multi or arabic")

        hints = tuple(self.language_hints)

        if not hints or len(hints) > 5 or len(set(hints)) != len(hints) or not all(isinstance(h, str) and HINT_CODE.match(h) for h in hints):
            raise ValueError("language_hints are 1 to 5 different base language codes, such as ar and en (not ar-EG)")

        try:
            terms = check_keyterms(self.keyterms)
        except VocabularyError as error:
            raise ValueError(str(error)) from None

        object.__setattr__(self, "language_hints", hints)
        object.__setattr__(self, "keyterms", terms)

    @property
    def label(self) -> str:
        """The model name as recorded with every segment: the model, and a fingerprint of the keyterms when the server has any (so a transcript says
        which vocabulary the server was configured with). The fingerprint describes the server's configuration: keyterms are SENT only with the
        code-switching (multi) and English requests, never with the Egyptian Arabic baseline (``query_for``)."""

        if not self.keyterms:
            return self.model

        return f"{self.model}.kt-" + hashlib.sha256("\n".join(self.keyterms).encode("utf-8")).hexdigest()[:8]


@dataclass(frozen=True)
class DeepgramReply:
    """What a transport returns for one request: the HTTP status and the parsed JSON body (None when the body was not a JSON object)."""

    status: int
    body: Optional[Mapping[str, Any]] = field(default=None, repr=False)


class DeepgramTransport(Protocol):
    """Sends one WAV to the pre-recorded route with the given query parameters and returns the reply. It raises ``TimeoutError`` for a timeout and
    ``ConnectionError`` for any other failure to reach the provider. It owns the address and the credential; the adapter owns neither."""

    async def listen(self, wav: bytes, query: Mapping[str, Any]) -> DeepgramReply:
        ...


Sleep = Callable[[float], Awaitable[None]]


def wav_from_pcm(pcm: bytes, rate_hz: int = SAMPLE_RATE_HZ) -> bytes:
    """Mono 16-bit WAV around the PCM (16 kHz: Deepgram takes it as it is, nothing is resampled)."""

    return (
        b"RIFF" + struct.pack("<I", 36 + len(pcm)) + b"WAVE"
        + b"fmt " + struct.pack("<IHHIIHH", 16, 1, 1, rate_hz, rate_hz * BYTES_PER_SAMPLE, BYTES_PER_SAMPLE, 16)
        + b"data" + struct.pack("<I", len(pcm)) + pcm
    )


Query = Dict[str, Union[str, Tuple[str, ...]]]


def query_for(language: Optional[str], options: DeepgramOptions) -> Query:
    """The query parameters of one request. ``language`` is what the segmenting adapter passes (``LANGUAGE_CODES``): ``ar``, ``en``, ``mixed`` (the
    code-switching mode) or None (Auto, sent as Arabic). A tuple value is a parameter repeated once per item (``language_hint``, ``keyterm``)."""

    query: Query = {
        "model": options.model,
        "punctuate": "true",
        "smart_format": "true" if options.smart_format else "false",
        "mip_opt_out": "true",
    }

    if language == "en":
        query["language"] = "en"
    elif language == "mixed" and options.mixed == "multi":
        query["language"] = "multi"
        query["language_hint"] = options.language_hints
    else:
        query["language"] = options.arabic

    if options.keyterms and query["language"] in ("multi", "en"):          # never with the Arabic baseline
        query["keyterm"] = options.keyterms

    return query


def transcript_of(body: Mapping[str, Any]) -> str:
    """``results.channels[0].alternatives[0].transcript``; anything else in the reply is not read. A reply without it is not an answer."""

    try:
        text = body["results"]["channels"][0]["alternatives"][0]["transcript"]
    except (KeyError, IndexError, TypeError):
        raise SttFailure("stt_bad_response") from None

    if not isinstance(text, str):
        raise SttFailure("stt_bad_response")

    return text.strip()[:MAX_TEXT_CHARS]


async def listen_with_retries(transport: DeepgramTransport, wav: bytes, query: Mapping[str, Any], sleep: Sleep) -> Mapping[str, Any]:
    """One request, repeated after a rate limit, a server error or a timeout (a growing pause, ``MAX_ATTEMPTS`` tries). Anything else, or the last failure,
    is an ``SttFailure`` with a short code and a few numbers (attempts, last status, request size, what the transport saw): never any text, audio or key."""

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
            reply = await transport.listen(wav, query)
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


def gate_problems(settings: DeepgramSettings, transport: Optional[DeepgramTransport]) -> List[str]:
    """Why the adapter is closed right now, as sentences for a person (empty when it is open). Never mentions a value."""

    problems: List[str] = []

    if not settings.enabled:
        problems.append("The Deepgram integration is not enabled.")

    if not settings.contract_verified:
        problems.append("The provider contract is not marked verified in the settings.")

    if not CONTRACT_VERIFIED_IN_WRITING and not settings.graduation_demo:
        problems.append("The privacy gate is closed: the written verification of REQUIRED_BEFORE_LIVE_USE (Deepgram) has not been recorded in the code.")

    if transport is None:
        problems.append("No transport is supplied.")
    else:
        reason = getattr(transport, "not_ready_because", None)
        why = reason() if callable(reason) else None

        if why:
            problems.append(why)                  # a configuration reason (the credential is missing), kept apart from the gate sentence

    return problems


@dataclass(frozen=True)
class DeepgramTranscription:
    """What ``DeepgramSegmentTranscriber`` returns for one piece: the text, and the language asked for when it was named (None for Auto/Mixed: the voice
    service then reads the language from the text, as with Hamsa)."""

    text: str
    language: Optional[str] = None


class DeepgramSegmentTranscriber:
    """Recognises ONE piece of speech with Deepgram. The segmenting adapter asks its gate (``closed_because``) before it opens any stream; it also refuses on its
    own, so no request can be made while the gate is closed."""

    max_span_ms = SEGMENT_MAX_MS

    def __init__(self, settings: DeepgramSettings = DeepgramSettings(), *, transport: Optional[DeepgramTransport] = None,
                 options: DeepgramOptions = DeepgramOptions(), sleep: Sleep = asyncio.sleep) -> None:
        self._settings = settings
        self._transport = transport
        self._options = options
        self._sleep = sleep

    @property
    def model_name(self) -> str:
        return self._options.label

    @property
    def options(self) -> DeepgramOptions:
        return self._options

    def closed_because(self) -> List[str]:
        return gate_problems(self._settings, self._transport)

    async def transcribe_async(self, pcm_s16le: bytes, sample_rate_hz: int, language: Optional[str]) -> DeepgramTranscription:
        problems = self.closed_because()

        if problems:
            raise SttUnavailable(problems[0])

        if sample_rate_hz != SAMPLE_RATE_HZ or len(pcm_s16le) % BYTES_PER_SAMPLE:
            raise SttFailure("bad_audio_chunk")

        assert self._transport is not None
        body = await listen_with_retries(self._transport, wav_from_pcm(pcm_s16le), query_for(language, self._options), self._sleep)

        return DeepgramTranscription(text=transcript_of(body), language=language if language in ("ar", "en") else None)
