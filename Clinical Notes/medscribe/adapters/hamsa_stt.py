"""The Hamsa speech-to-text adapter, behind ``SpeechToTextPort``. It is CLOSED: it sends nothing anywhere until a reviewed code change opens it.

What it is. Hamsa (tryhamsa.com, "Hamsa AI, Inc.") is the INTENDED speech provider of the Clinical Notes voice workflow. The request this module builds is the one
the project's own phone gateway (the Receptionist voice call system) already sends to Hamsa in production over the realtime WebSocket: a JSON message
``{"type": "stt", "payload": {"audioBase64": <24 kHz mono 16-bit WAV>, "language": "ar"|"en", "isEosEnabled": ..., "eosThreshold": 0.3, "model": "s3"}}``
answered by one plain string (after status strings such as ``[THINKING]``, which are never a transcript). The audio the voice service gives this module is
16 kHz; it is converted to the gateway's 24 kHz here. This module turns that audio into those requests and the answers into recognition results, and
nothing else. THIS CODE HAS NOT BEEN RUN AGAINST THE LIVE SERVICE: the message format is the gateway's, but the Clinical Notes usage (many short stretches
of a consultation, English and mixed speech, EOS off) has not been exercised, and every such behaviour is listed as untested in docs/VOICE_HAMSA_INTEGRATION.md.

Two ways to use it: ``HamsaSpeechToText`` sends fixed windows of the recording (no speech finding, no speaker labels); ``HamsaSegmentTranscriber`` recognises
ONE stretch of speech and is what ``medscribe_live.hamsa_pipeline`` wires behind the segmenting adapter (stretches found at pauses, optional voice labels
from a separate local diarizer, because Hamsa's realtime answer is text only).

What it does not hold. No address, no credential, no header and no network code: those belong to the ``transport`` it is given (the live one is
``medscribe_live.hamsa_transport``, which holds the key only through a function that reads it at the moment of a request). The adapter itself never
sees a credential, reads no setting from the machine, writes no file and keeps no audio or text after a result has been returned.

Why it is closed. Three things hold at once before it will open a stream: the settings say it is enabled and its contract verified, the module
constant ``CONTRACT_VERIFIED_IN_WRITING`` is True, and a transport was supplied. The constant is False in this repository and stays False until the
items of ``REQUIRED_BEFORE_LIVE_USE`` have been verified in writing (the provider's identity and terms, retention, the training-data exclusion, the
hospital's authorization, recording consent). Flipping it is a reviewed change to this file, not a setting. Tests flip it for themselves, with a
fake transport and synthetic audio.

What the interface can and cannot do (``CAPABILITIES``):

* languages: Arabic or English per request. Auto and Mixed are sent as Arabic: Hamsa's own documentation (docs.tryhamsa.com) says ``ar`` already covers
  "all dialects, auto-detected" (Egyptian, Gulf, Levantine, Iraqi) and that its models are built to handle speech that switches between Arabic and English
  within one recording, so this is the provider's own documented approach, not an assumption carried over from the phone gateway. What is still UNTESTED
  is this project's own accuracy on a real mixed Egyptian-medical recording, which no documentation can answer and only a real run can, and is said so
  in the capabilities notes. There remains no separate dialect parameter: Egyptian Arabic is simply ``ar``;
* the reply is text only: no speaker labels, no confidence, no timestamps, no partial results. So this module never names a speaker (labels, when there are any,
  come from a separate local diarizer and the doctor confirms every role), never claims a confidence, and a segment's times are the bounds of the audio sent;
* the audio is one mono 16-bit 24 kHz WAV per request: a window of at most ``WINDOW_SECONDS`` (a limit the page does not state: an assumption) or one spoken
  stretch of at most ``SEGMENT_MAX_MS``.

Errors: a rate limit and a server error or timeout are retried a few times with a growing pause; anything else, and an exhausted retry, ends the
stream with ``SttFailure`` carrying a short code and never any text.
"""

from __future__ import annotations

import asyncio
import base64
import struct
import sys
import time
from array import array
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, List, Mapping, Optional, Protocol

from medscribe.domain.enums import Language
from medscribe.ports.speech_to_text import (
    MAX_AUDIO_CHUNK_BYTES,
    AudioChunk,
    SttCapabilities,
    SttFailure,
    SttResult,
    SttStream,
    SttUnavailable,
    StreamConfig,
)

# False in this repository. Opening this adapter is a reviewed change to this line, after REQUIRED_BEFORE_LIVE_USE is verified in writing.
CONTRACT_VERIFIED_IN_WRITING = False

REQUIRED_BEFORE_LIVE_USE = (
    "the provider's API documentation for streaming and batch transcription (endpoints, protocol, message formats) -- READ at docs.tryhamsa.com: the "
    "realtime REST (`/v1/realtime/stt`) and WebSocket (`wss://api.tryhamsa.com/v1/realtime/ws`) routes match what this module already sends; the only "
    "batch-like routes (`/v2/tts/voices/extract-transcription`, `/v2/jobs/generate-transcription-ai-content`) need a pre-hosted public URL and return "
    "flat text with no timestamps or speaker labels, so neither is usable here without a privacy regression and a loss of what clinical review needs",
    "the authentication method and how the credential is issued, stored and rotated (never in the repository or in .env.example)",
    "how speaker diarization is reported, and whether labels are stable for a whole stream",
    "the confidence scale (0..1 or other) and whether it is calibrated per language and dialect",
    "the language and dialect codes (Egyptian Arabic, Modern Standard Arabic, Gulf, English, and Arabic-English code-switching) -- READ at "
    "docs.tryhamsa.com: there is only `ar` (\"all dialects, auto-detected\": Egyptian, Gulf, Levantine, Iraqi, no separate MSA code) and `en`; "
    "Arabic-English code-switching within one recording is documented as supported. Still needed: this project's own verification of accuracy on a "
    "real Egyptian or mixed medical recording, which no documentation can supply",
    "the data processing agreement: residency, retention of audio and transcripts, sub-processors, deletion on request",
    "written authorization from the hospital to send consultation audio to the provider, and the patient-consent basis for it",
    "a security review of the transport (TLS, certificate pinning policy, network egress allow-list)",
    "a test account with synthetic audio, to verify every item above before any real consultation is recorded",
    "which company and product the account belongs to (Hamsa AI, Inc. at tryhamsa.com, or Hams.AI of Riyadh at hams.ai: they are different), and the contracting legal entity and country",
    "a written statement that audio, transcripts and anything derived from them are not used to train or improve any model, or an agreed exclusion in the order form (the public terms grant a training licence)",
    "the authentication form: the project's phone-call system sends the key in the WebSocket address (the proven form, used here), so written confirmation that the credential may travel in a URL query string for consultation audio, or that the header form works, because an address can be written to logs",
)

CAPABILITIES = SttCapabilities(
    languages=("ar", "en", "mixed", "auto"),
    diarization=False,
    confidence=False,
    timestamps="audio_window",
    partials=False,
    call_timeout_seconds=90.0,           # a request may be retried (3 attempts of up to 30 s each): longer than the voice service's default wait
    notes=(
        "Arabic or English per request. Arabic is the request language for Auto/Mixed: Hamsa's own documentation says its models handle speech that "
        "switches between Arabic and English within one recording, so this is its documented approach, not a guess; this project's own accuracy on a "
        "real mixed recording of medical speech is UNTESTED.",
        "No dialect setting: Egyptian Arabic is sent as Arabic. Hamsa's own documentation confirms `ar` already covers all dialects, auto-detected.",
        "No speaker labels: every speaker role stays unknown and the doctor cannot assign one in the voice transcript.",
        "No confidence score: every segment is reported as unknown confidence for the doctor to check.",
        "No word timings: a segment's times are only the bounds of the audio that was sent.",
    ),
)

LANGUAGE_CODES = {Language.AR: "ar", Language.EN: "en", Language.MIXED: "ar", Language.AUTO: "ar"}
DEFAULT_MODEL = "s3"                     # the model the project's gateway uses
EOS_THRESHOLD = 0.3                      # the value the gateway sends
WIRE_RATE_HZ = 24_000                    # what the gateway sends (WAV, mono, 16-bit)
SAMPLE_RATE_HZ = 16_000
BYTES_PER_SAMPLE = 2
WINDOW_SECONDS = 15                      # an assumption: the page states no limit for one request
WINDOW_BYTES = WINDOW_SECONDS * SAMPLE_RATE_HZ * BYTES_PER_SAMPLE
MAX_ATTEMPTS = 3
TRANSIENT_STATUSES = frozenset({429, 500, 502, 503, 504})
STATUS_CODES = {400: "stt_bad_request", 401: "stt_auth_failed", 402: "stt_account_blocked", 403: "stt_auth_failed", 413: "stt_payload_rejected", 429: "stt_rate_limited"}
MAX_TEXT_CHARS = 8_000
REALTIME_PATH = "realtime/stt"
SEGMENT_MAX_MS = 10_000                  # one stretch of speech per request, never more than this (the gateway's turns are a few seconds; a longer stretch is cut at a quiet moment, and a stretch the provider fails on is split in half and tried again)


@dataclass(frozen=True)
class HamsaSettings:
    """Deliberately holds no endpoint and no credential.

    ``synthetic_fixture_test`` is the ONE narrower route: it lets ``scripts/check_hamsa_synthetic.py`` (and tests) send the project's own generated test
    recordings, and nothing else, without the privacy gate that guards real patient recordings. That script refuses to send anything that is not a listed
    fixture with a matching SHA-256, and runs only on a person's explicit authorization (a setting made in that person's own window and a command-line flag). The server never
    sets it (a test checks that no other code in the repository does), so it cannot carry a consultation.

    ``graduation_demo`` is the OTHER narrow route, for the graduation-project demo: fictional consultations spoken or uploaded by consenting team members. It is set
    only by ``scripts/serve_clinical_ai.py --graduation-demo``, and only when the person who starts the server has also authorized it in their own window; the page then
    needs that person's attestation before anything is sent, every segment is labelled ``s3-graduation-demo``, and the synthetic patient list limits who a session can
    be about (``medscribe_demo/demo_tier.py``). It does NOT open the privacy gate for real patient recordings: that stays ``CONTRACT_VERIFIED_IN_WRITING``."""

    enabled: bool = False
    contract_verified: bool = False
    synthetic_fixture_test: bool = False
    graduation_demo: bool = False


@dataclass(frozen=True)
class HamsaOptions:
    """What the documented interface lets a caller choose. Left None, a parameter is not sent and the provider's default applies."""

    model: Optional[str] = DEFAULT_MODEL
    end_of_speech: Optional[bool] = False           # off: each request is one finished stretch of speech, and the whole of it is wanted
    window_seconds: int = WINDOW_SECONDS

    def __post_init__(self) -> None:
        if not 1 <= self.window_seconds <= WINDOW_SECONDS:
            raise ValueError(f"window_seconds is between 1 and {WINDOW_SECONDS}")

        if self.model is not None and not (1 <= len(self.model) <= 32 and self.model.replace("-", "").replace("_", "").replace(".", "").isalnum()):
            raise ValueError("model is a short name")


@dataclass(frozen=True)
class HamsaReply:
    """What a transport returns for one request: the HTTP status and the parsed JSON body (None when the body was not a JSON object)."""

    status: int
    body: Optional[Mapping[str, Any]] = field(default=None, repr=False)


class HamsaTransport(Protocol):
    """Sends one JSON request to the provider's realtime route and returns its reply. It raises ``TimeoutError`` for a timeout and ``ConnectionError``
    for any other failure to reach the provider. It owns the address and the credential; the adapter owns neither."""

    async def post_json(self, path: str, body: Mapping[str, Any]) -> HamsaReply:
        ...


Sleep = Callable[[float], Awaitable[None]]


def wav_from_pcm(pcm: bytes, rate_hz: int = WIRE_RATE_HZ) -> bytes:
    """Mono 16-bit WAV around the PCM, labelled with ``rate_hz`` (24 kHz, the gateway's format, unless said otherwise)."""

    return (
        b"RIFF" + struct.pack("<I", 36 + len(pcm)) + b"WAVE"
        + b"fmt " + struct.pack("<IHHIIHH", 16, 1, 1, rate_hz, rate_hz * BYTES_PER_SAMPLE, BYTES_PER_SAMPLE, 16)
        + b"data" + struct.pack("<I", len(pcm)) + pcm
    )


def resample_16k_to_24k(pcm: bytes) -> bytes:
    """16 kHz -> 24 kHz mono 16-bit by linear interpolation (three output samples for every two input samples). Pure Python, no dependency.

    Up-sampling adds no information: it only puts the audio in the format the provider's working integration sends. Linear interpolation leaves faint
    imaging above 8 kHz, which speech recognition ignores; the effect on recognition accuracy has not been measured."""

    if len(pcm) % BYTES_PER_SAMPLE:
        raise ValueError("whole 16-bit samples only")

    x = array("h")
    x.frombytes(pcm)

    if sys.byteorder == "big":
        x.byteswap()

    n = len(x)
    out = array("h")

    if n:
        pairs = n // 2

        for k in range(pairs):
            a, b = x[2 * k], x[2 * k + 1]
            nxt = x[2 * k + 2] if 2 * k + 2 < n else b
            out.append(a)
            out.append((a + 2 * b + 1) // 3)
            out.append((2 * b + nxt + 1) // 3)

        if n % 2:
            out.append(x[n - 1])
            out.append(x[n - 1])
            out.append(x[n - 1])

    if sys.byteorder == "big":
        out.byteswap()

    return out.tobytes()


def request_body(pcm16k: bytes, language_code: str, options: "HamsaOptions") -> dict[str, Any]:
    """The payload of one request: the gateway's ``audioBase64`` / ``language`` / ``isEosEnabled`` / ``eosThreshold`` / ``model``."""

    body: dict[str, Any] = {
        "audioBase64": base64.b64encode(wav_from_pcm(resample_16k_to_24k(pcm16k), WIRE_RATE_HZ)).decode("ascii"),
        "language": language_code,
    }

    if options.end_of_speech is not None:
        body["isEosEnabled"] = options.end_of_speech
        body["eosThreshold"] = EOS_THRESHOLD

    if options.model is not None:
        body["model"] = options.model

    return body


async def post_with_retries(transport: "HamsaTransport", body: Mapping[str, Any], sleep: "Sleep") -> Mapping[str, Any]:
    """One request, repeated after a rate limit, a server error or a timeout (a growing pause, ``MAX_ATTEMPTS`` tries). Anything else, or the last failure,
    is an ``SttFailure`` with a short code, the layer it belongs to and a few numbers about the attempts (how many, the last status, the size of the request,
    what the transport saw): never any text, audio or credential."""

    failure = "stt_failure"
    status: Optional[int] = None
    request_bytes = len(str(body.get("audioBase64", ""))) if isinstance(body, Mapping) else 0
    attempts = 0

    def failed(code: str) -> SttFailure:
        seen = getattr(transport, "last_attempt", None)
        extra = dict(seen) if isinstance(seen, Mapping) else {}

        return SttFailure(code, detail={**extra, "attempts": attempts, "last_status": status, "request_bytes": request_bytes})

    for attempt in range(MAX_ATTEMPTS):
        if attempt:
            await sleep(0.5 * (2 ** (attempt - 1)))

        attempts += 1

        try:
            reply = await transport.post_json(REALTIME_PATH, body)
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


def gate_problems(settings: HamsaSettings, transport: Optional[HamsaTransport]) -> List[str]:
    """Why the adapter is closed right now, as sentences for a person (empty when it is open). Never mentions a value."""

    problems: List[str] = []

    if not settings.enabled:
        problems.append("The Hamsa integration is not enabled.")

    if not settings.contract_verified:
        problems.append("The provider contract is not marked verified in the settings.")

    if not CONTRACT_VERIFIED_IN_WRITING and not settings.synthetic_fixture_test and not settings.graduation_demo:
        problems.append("The privacy gate is closed: the written verification of REQUIRED_BEFORE_LIVE_USE has not been recorded in the code.")

    if transport is None:
        problems.append("No transport is supplied.")
    else:
        reason = getattr(transport, "not_ready_because", None)
        why = reason() if callable(reason) else None

        if why:
            problems.append(why)                  # a configuration reason that is not a safety rule (the credential is missing), kept apart from the gate sentence

    return problems


class HamsaSpeechToText:

    capabilities = CAPABILITIES
    deployment = "external"

    def __init__(
        self,
        settings: HamsaSettings = HamsaSettings(),
        *,
        transport: Optional[HamsaTransport] = None,
        options: HamsaOptions = HamsaOptions(),
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self._settings = settings
        self._transport = transport
        self._options = options
        self._sleep = sleep

    @property
    def provider_name(self) -> str:
        return "hamsa"

    @property
    def model_name(self) -> Optional[str]:
        return self._options.model

    @property
    def synthetic(self) -> bool:
        return False

    def closed_because(self) -> List[str]:
        return gate_problems(self._settings, self._transport)

    async def open_stream(self, config: StreamConfig) -> SttStream:
        problems = self.closed_because()

        if problems:
            raise SttUnavailable(problems[0])

        code = LANGUAGE_CODES.get(config.language)

        if code is None:
            raise SttUnavailable(f"The language mode '{config.language.value}' is not supported by the documented interface (Arabic or English only).")

        if config.sample_rate_hz != SAMPLE_RATE_HZ or config.encoding != "pcm_s16le":
            raise SttUnavailable("Only 16 kHz mono signed 16-bit PCM audio is supported.")

        assert self._transport is not None  # closed_because() has said so

        return _HamsaStream(self._transport, code, self._options, self._sleep)


class _HamsaStream:

    def __init__(self, transport: HamsaTransport, language_code: str, options: HamsaOptions, sleep: Sleep) -> None:
        self._transport = transport
        self._language = language_code
        self._options = options
        self._sleep = sleep
        self._buffer = bytearray()
        self._sent_bytes = 0
        self._ready: List[SttResult] = []
        self._last_seq = 0
        self._windows = 0
        self._done = False

    async def send(self, chunk: AudioChunk) -> None:
        if self._done:
            raise SttFailure("stream_closed")

        data = chunk.data

        if not isinstance(data, (bytes, bytearray)) or not 0 < len(data) <= MAX_AUDIO_CHUNK_BYTES or len(data) % BYTES_PER_SAMPLE:
            raise SttFailure("bad_audio_chunk")

        if chunk.seq != self._last_seq + 1:
            raise SttFailure("chunk_out_of_order")

        self._last_seq = chunk.seq
        self._buffer.extend(data)
        window = self._options.window_seconds * SAMPLE_RATE_HZ * BYTES_PER_SAMPLE

        while len(self._buffer) >= window:
            await self._recognise(bytes(self._buffer[:window]))
            del self._buffer[:window]

    async def poll(self) -> List[SttResult]:
        if self._done:
            raise SttFailure("stream_closed")

        out, self._ready = self._ready, []

        return out

    async def finish(self) -> List[SttResult]:
        if self._done:
            raise SttFailure("stream_closed")

        try:
            if self._buffer:
                audio, self._buffer = bytes(self._buffer), bytearray()
                await self._recognise(audio)
        finally:
            self._done = True

        out, self._ready = self._ready, []

        return out

    async def abort(self) -> None:
        self._done = True
        self._buffer = bytearray()
        self._ready = []

    # ---- one request -----------------------------------------------------------------------------------------------------------------

    def _body(self, audio: bytes) -> dict[str, Any]:
        return request_body(audio, self._language, self._options)

    async def _recognise(self, audio: bytes) -> None:
        start_ms = self._sent_bytes * 1000 // (SAMPLE_RATE_HZ * BYTES_PER_SAMPLE)
        end_ms = (self._sent_bytes + len(audio)) * 1000 // (SAMPLE_RATE_HZ * BYTES_PER_SAMPLE)
        self._sent_bytes += len(audio)
        self._windows += 1
        reply = await self._post(self._body(audio))
        text = reply.get("text")

        if not isinstance(text, str):
            raise SttFailure("stt_bad_response")

        text = text.strip()[:MAX_TEXT_CHARS]

        if not text:                                   # silence or nothing recognised: no segment, never an invented one
            return

        self._ready.append(SttResult(is_final=True, text=text, start_ms=start_ms, end_ms=end_ms, result_id=f"hamsa:{self._windows}"))

    async def _post(self, body: Mapping[str, Any]) -> Mapping[str, Any]:
        return await post_with_retries(self._transport, body, self._sleep)


@dataclass(frozen=True)
class HamsaTranscription:
    """What ``HamsaSegmentTranscriber`` returns for one stretch: the text, and no language (Hamsa's answer does not say which one it heard)."""

    text: str
    language: Optional[str] = None


class HamsaSegmentTranscriber:
    """Recognises ONE stretch of speech with Hamsa. It has the same privacy gate as ``HamsaSpeechToText`` (``closed_because``), which the segmenting adapter
    asks before it opens any stream; it also refuses on its own, so no request can be made while the gate is closed."""

    max_span_ms = SEGMENT_MAX_MS

    def __init__(self, settings: HamsaSettings = HamsaSettings(), *, transport: Optional[HamsaTransport] = None, options: HamsaOptions = HamsaOptions(),
                 sleep: Sleep = asyncio.sleep, pace_seconds: float = 0.0, clock: Callable[[], float] = time.monotonic) -> None:
        if not 0.0 <= pace_seconds <= 30.0:
            raise ValueError("pace_seconds is between 0 and 30")

        self._settings = settings
        self._transport = transport
        self._options = options
        self._sleep = sleep
        self._pace = pace_seconds                      # the least time between two requests: 0 = as fast as the provider answers (set it if the provider limits the rate)
        self._clock = clock
        self._last_request: Optional[float] = None

    @property
    def model_name(self) -> Optional[str]:
        return self._options.model

    def closed_because(self) -> List[str]:
        return gate_problems(self._settings, self._transport)

    async def _keep_pace(self) -> None:
        if self._pace and self._last_request is not None:
            wait = self._pace - (self._clock() - self._last_request)

            if wait > 0:
                await self._sleep(wait)

        self._last_request = self._clock()

    async def transcribe_async(self, pcm_s16le: bytes, sample_rate_hz: int, language: Optional[str]) -> HamsaTranscription:
        problems = self.closed_because()

        if problems:
            raise SttUnavailable(problems[0])

        if sample_rate_hz != SAMPLE_RATE_HZ:
            raise SttFailure("bad_audio_chunk")

        assert self._transport is not None
        code = language if language in ("ar", "en") else "ar"          # Auto/Mixed: Hamsa's own docs say its models handle Arabic-English code-switching in "ar"
        await self._keep_pace()
        reply = await post_with_retries(self._transport, request_body(pcm_s16le, code, self._options), self._sleep)
        text = reply.get("text")

        if not isinstance(text, str):
            raise SttFailure("stt_bad_response")

        return HamsaTranscription(text=text.strip()[:MAX_TEXT_CHARS])
