"""The ElevenLabs speech-to-text adapter (Scribe), behind ``SpeechToTextPort``. It is CLOSED: it sends nothing anywhere until a reviewed code change opens it,
or until the person who starts the server takes the narrow graduation-demo route (fictional consultations only).

What it is. ElevenLabs offers BATCH transcription: one HTTPS request carries the WHOLE recording and the answer holds the words with their start and end times and,
when asked, a speaker label for every word. That fits the passive scribe better than a service that answers one short stretch at a time: the recording is
sent once, nothing is cut on this computer, and the speaker groups come from the provider. The request and the reply below are the ones its API reference documents
(``POST https://api.elevenlabs.io/v1/speech-to-text``, header ``xi-api-key``, ``multipart/form-data`` with ``model_id``, ``file``, ``language_code``, ``diarize``,
``num_speakers``, ``timestamps_granularity``, ``tag_audio_events``; the answer has ``language_code``, ``language_probability``, ``text`` and ``words`` with ``text``,
``start``, ``end``, ``type`` and ``speaker_id``). THIS CODE HAS NOT BEEN RUN AGAINST THE LIVE SERVICE: every test of it uses a fake transport and synthetic audio.

What it does not hold. No address, no credential, no header and no network code: those belong to the ``transport`` it is given (the live one is
``medscribe_live.elevenlabs_transport``, which obtains the key through a function at the moment of a request). The adapter reads no setting from the machine, writes
no file and keeps no audio or text after the results have been returned.

Why it is closed. Three things hold at once before it will open a stream: the settings say it is enabled and its contract verified, the module constant
``CONTRACT_VERIFIED_IN_WRITING`` is True (or one of the two narrow routes is on: ``synthetic_fixture_test`` for the generated test recordings, ``graduation_demo``
for fictional consultations) and a transport was supplied. The constant is False in this repository and stays False until the items of ``REQUIRED_BEFORE_LIVE_USE``
have been verified in writing. It is NOT the same gate as the Hamsa one: each provider is a different data processor with its own terms, so each has its own.

What the interface can and cannot do (``CAPABILITIES``):

* languages: Arabic or English can be named; Auto and Mixed send NO language, so the provider detects it. How it handles Arabic and English inside one
  recording is NOT documented, and Egyptian Arabic has no setting of its own: both are untested and the capabilities say so;
* speaker labels come from the provider (``speaker_0``, ``speaker_1`` ...) when diarization is asked for. They are groups of voices, never roles: the doctor
  confirms who each one is, exactly as with any other provider;
* times are the words' own start and end times, so a segment's times are real positions in the recording;
* the reply carries a log-probability for each word, but it is not a calibrated confidence and this adapter does NOT turn it into one: every segment is reported
  with unknown confidence for the doctor to check (the page says so). It is a candidate for a later, measured use;
* an audio event such as "(laughter)" is not asked for and is dropped if the provider sends one: it is not part of the consultation.

Errors: a rate limit, a server error and a timeout are retried a few times with a growing pause; anything else, and an exhausted retry, ends the stream with
``SttFailure`` carrying a short code, its layer and a few numbers, never any text, audio or credential.
"""

from __future__ import annotations

import asyncio
import re
import struct
from dataclasses import dataclass, field, replace
from typing import Any, Awaitable, Callable, Dict, List, Mapping, Optional, Protocol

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

# False in this repository. Opening this adapter for real patient recordings is a reviewed change to this line, after REQUIRED_BEFORE_LIVE_USE is verified in writing.
CONTRACT_VERIFIED_IN_WRITING = False

REQUIRED_BEFORE_LIVE_USE = (
    "the contracting legal entity, its country, and which ElevenLabs product and plan the account belongs to",
    "the data processing agreement: residency, retention of audio and transcripts (logging is ON by default; the documented zero-retention mode is for Enterprise customers only), sub-processors, deletion on request",
    "a written statement that audio, transcripts and anything derived from them are not used to train or improve any model",
    "written authorization from the hospital to send consultation audio to the provider, and the patient-consent basis for it",
    "how Arabic is handled: dialects (Egyptian Arabic in particular) and Arabic-English code-switching inside one recording, and the accuracy the provider can state for them",
    "how speaker diarization is reported, how many speakers it separates reliably, and whether labels are stable for a whole recording",
    "what the word log-probabilities mean and whether they can be used as a calibrated confidence for each language",
    "a security review of the transport (TLS, key handling, network egress allow-list)",
    "a test account with synthetic audio, to verify every item above before any real consultation is recorded",
)

LANGUAGE_CODES: Dict[Language, Optional[str]] = {Language.AR: "ar", Language.EN: "en", Language.MIXED: None, Language.AUTO: None}   # None: no language is sent, the provider detects it
DEFAULT_MODEL = "scribe_v2"
SAMPLE_RATE_HZ = 16_000
BYTES_PER_SAMPLE = 2
MAX_RECORDING_BYTES = 12 * 60 * SAMPLE_RATE_HZ * BYTES_PER_SAMPLE           # the voice service's own limit: twelve minutes
MAX_ATTEMPTS = 3
TRANSIENT_STATUSES = frozenset({429, 500, 502, 503, 504})
STATUS_CODES = {400: "stt_bad_request", 401: "stt_auth_failed", 402: "stt_account_blocked", 403: "stt_auth_failed", 413: "stt_payload_rejected", 422: "stt_bad_request",
                429: "stt_rate_limited"}
DEFAULT_TIMEOUT_SECONDS = 120.0
MAX_TEXT_CHARS = 1_200                          # one segment; the voice service allows 4,000, and a doctor reads and corrects short ones
SENTENCE_BREAK_CHARS = 240                      # a sentence end closes a segment once it is this long
MAX_SEGMENT_MS = 30_000
SAME_VOICE_PAUSE_MS = 2_000                     # a longer silence closes a segment even when the same voice goes on
SPEAKER_LABEL = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
SENTENCE_END = (".", "?", "!", "؟", "۔")


def capabilities_for(timeout_seconds: float) -> SttCapabilities:
    return SttCapabilities(
        languages=("ar", "en", "mixed", "auto"),
        diarization=True,
        confidence=False,
        timestamps="utterance",
        partials=False,
        call_timeout_seconds=min(900.0, MAX_ATTEMPTS * timeout_seconds + 30.0),       # the whole recording is one request, retried: longer than the voice service's default wait
        notes=(
            "The whole recording is sent in ONE request and the words come back with their own times and speaker labels. Nothing is cut on this computer.",
            "Arabic or English can be named. Auto and Mixed send no language: the provider detects it. How it handles English words inside Arabic speech, and Egyptian Arabic, is UNTESTED.",
            "Speaker labels are groups of voices, not roles: the doctor confirms who each one is.",
            "No confidence score is used: the provider's word log-probabilities are not calibrated, so every segment is reported as unknown confidence for the doctor to check.",
        ),
    )


CAPABILITIES = capabilities_for(DEFAULT_TIMEOUT_SECONDS)


@dataclass(frozen=True)
class ElevenLabsSettings:
    """Deliberately holds no endpoint and no credential.

    ``synthetic_fixture_test`` lets ``scripts/check_elevenlabs_synthetic.py`` (and tests) send the project's own generated test recordings, and nothing else, without
    the privacy gate that guards real patient recordings. ``graduation_demo`` is the other narrow route: fictional consultations spoken or uploaded by consenting team
    members. It is set only by ``scripts/serve_clinical_ai.py --voice elevenlabs --graduation-demo`` and only when the person who starts the server has authorized it
    (``ELEVENLABS_DEMO_AUTHORIZED=yes``); the page then needs that person's attestation before anything is sent. Neither route opens the gate for real patient recordings."""

    enabled: bool = False
    contract_verified: bool = False
    synthetic_fixture_test: bool = False
    graduation_demo: bool = False


@dataclass(frozen=True)
class ElevenLabsOptions:
    """What the documented interface lets a caller choose. Left None, a parameter is not sent and the provider's default applies."""

    model: str = DEFAULT_MODEL
    max_speakers: Optional[int] = None
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS

    def __post_init__(self) -> None:
        if not (1 <= len(self.model) <= 32 and self.model.replace("-", "").replace("_", "").replace(".", "").isalnum()):
            raise ValueError("model is a short name")

        if self.max_speakers is not None and not (isinstance(self.max_speakers, int) and 1 <= self.max_speakers <= 32):
            raise ValueError("max_speakers is between 1 and 32")

        if not 10.0 <= self.timeout_seconds <= 600.0:
            raise ValueError("timeout_seconds is between 10 and 600")


@dataclass(frozen=True)
class ElevenLabsReply:
    """What a transport returns for one request: the HTTP status and the parsed JSON body (None when the body was not a JSON object)."""

    status: int
    body: Optional[Mapping[str, Any]] = field(default=None, repr=False)


class ElevenLabsTransport(Protocol):
    """Sends one transcription request (the WAV bytes and the form fields) and returns its reply. It raises ``TimeoutError`` for a timeout and ``ConnectionError``
    for any other failure to reach the provider. It owns the address and the credential; the adapter owns neither."""

    async def transcribe(self, wav: bytes, fields: Mapping[str, str]) -> ElevenLabsReply:
        ...


Sleep = Callable[[float], Awaitable[None]]


def wav_from_pcm(pcm: bytes, rate_hz: int = SAMPLE_RATE_HZ) -> bytes:
    """Mono 16-bit WAV around the PCM, labelled with ``rate_hz``."""

    return (
        b"RIFF" + struct.pack("<I", 36 + len(pcm)) + b"WAVE"
        + b"fmt " + struct.pack("<IHHIIHH", 16, 1, 1, rate_hz, rate_hz * BYTES_PER_SAMPLE, BYTES_PER_SAMPLE, 16)
        + b"data" + struct.pack("<I", len(pcm)) + pcm
    )


def form_fields(language_code: Optional[str], diarize: bool, options: ElevenLabsOptions) -> Dict[str, str]:
    """The form fields of one request, as the API reference names them. Only what is needed: logging, entity detection, redaction and the other options are left to the
    provider's defaults."""

    fields = {"model_id": options.model, "timestamps_granularity": "word", "tag_audio_events": "false", "diarize": "true" if diarize else "false"}

    if language_code:
        fields["language_code"] = language_code

    if diarize and options.max_speakers is not None:
        fields["num_speakers"] = str(options.max_speakers)

    return fields


def gate_problems(settings: ElevenLabsSettings, transport: Optional[ElevenLabsTransport]) -> List[str]:
    """Why the adapter is closed right now, as sentences for a person (empty when it is open). Never mentions a value."""

    problems: List[str] = []

    if not settings.enabled:
        problems.append("The ElevenLabs integration is not enabled.")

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
            problems.append(why)

    return problems


def _seconds(value: Any) -> Optional[float]:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value < 86_400 else None


def results_from_words(words: Any, *, diarized: bool) -> List[SttResult]:
    """Segments from the provider's words: a new one at every change of voice, at a pause, at the end of a long sentence, or when one grows too long. Anything that is
    not a word (spacing is kept as the separator it is; an audio event is dropped) never becomes text. Returns nothing for silence."""

    if not isinstance(words, list):
        raise SttFailure("stt_bad_response")

    segments: List[dict] = []
    current: Optional[dict] = None
    last_end: Optional[float] = None

    for item in words:
        if not isinstance(item, Mapping):
            continue

        kind = item.get("type", "word")
        text = item.get("text")

        if kind == "spacing":
            if current is not None and isinstance(text, str) and text:
                current["pieces"].append(" " if not text.strip() else text)

            continue

        if kind != "word" or not isinstance(text, str) or not text.strip():
            continue                                                         # an audio event or an empty word: not part of the consultation

        start, end = _seconds(item.get("start")), _seconds(item.get("end"))
        speaker = item.get("speaker_id") if diarized else None
        label = speaker if isinstance(speaker, str) and SPEAKER_LABEL.match(speaker) else None

        if start is None or end is None or end < start:
            raise SttFailure("stt_bad_response")

        close = False

        if current is not None:
            gap_ms = (start - (last_end if last_end is not None else start)) * 1000
            length = sum(len(p) for p in current["pieces"])
            ends_sentence = current["last"].endswith(SENTENCE_END)
            close = (label != current["label"] or gap_ms > SAME_VOICE_PAUSE_MS or (end - current["start"]) * 1000 > MAX_SEGMENT_MS
                     or length + len(text) > MAX_TEXT_CHARS or (ends_sentence and length >= SENTENCE_BREAK_CHARS))

        if current is None or close:
            current = {"label": label, "start": start, "end": end, "pieces": [], "last": ""}
            segments.append(current)
        elif current["pieces"] and not current["pieces"][-1].endswith(" "):
            current["pieces"].append(" ")                                    # words with no spacing entry between them

        current["pieces"].append(text.strip())
        current["last"] = text.strip()
        current["end"] = end
        last_end = end

    results: List[SttResult] = []

    for number, segment in enumerate(segments, start=1):
        text = re.sub(r"\s+", " ", "".join(segment["pieces"])).strip()

        if text:
            results.append(SttResult(is_final=True, text=text, start_ms=int(segment["start"] * 1000), end_ms=int(segment["end"] * 1000),
                                     speaker_label=segment["label"], result_id=f"elevenlabs:{number}"))

    return results


def results_from_reply(body: Mapping[str, Any], *, diarized: bool, audio_ms: int) -> List[SttResult]:
    """The segments of a reply. With word timings: one per turn (see ``results_from_words``). Without them (the provider sent only ``text``): one segment spanning the
    recording, and no speaker label, because nothing says where a voice changes."""

    words = body.get("words")

    if isinstance(words, list):
        return results_from_words(words, diarized=diarized)

    text = body.get("text")

    if not isinstance(text, str):
        raise SttFailure("stt_bad_response")

    text = re.sub(r"\s+", " ", text).strip()[:MAX_TEXT_CHARS]

    return [SttResult(is_final=True, text=text, start_ms=0, end_ms=audio_ms, result_id="elevenlabs:1")] if text else []


class ElevenLabsSpeechToText:

    deployment = "external"

    def __init__(
        self,
        settings: ElevenLabsSettings = ElevenLabsSettings(),
        *,
        transport: Optional[ElevenLabsTransport] = None,
        options: ElevenLabsOptions = ElevenLabsOptions(),
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self._settings = settings
        self._transport = transport
        self._options = options
        self._sleep = sleep
        self.capabilities = capabilities_for(options.timeout_seconds)
        self.startup_notices: List[str] = []

    @property
    def provider_name(self) -> str:
        return "elevenlabs"

    @property
    def model_name(self) -> Optional[str]:
        return self._options.model

    @property
    def synthetic(self) -> bool:
        return False

    @property
    def diarizer_name(self) -> str:
        return "ElevenLabs (the provider groups the voices; the doctor confirms the roles)"

    def closed_because(self) -> List[str]:
        return gate_problems(self._settings, self._transport)

    def forget(self, session_ref: str) -> None:                              # nothing is kept between requests: the audio lives only in a stream
        return None

    async def open_stream(self, config: StreamConfig) -> SttStream:
        problems = self.closed_because()

        if problems:
            raise SttUnavailable(problems[0])

        if config.language not in LANGUAGE_CODES:
            raise SttUnavailable(f"The language mode '{config.language.value}' is not supported by this adapter.")

        if config.sample_rate_hz != SAMPLE_RATE_HZ or config.encoding != "pcm_s16le":
            raise SttUnavailable("Only 16 kHz mono signed 16-bit PCM audio is supported.")

        assert self._transport is not None                                   # closed_because() has said so

        return _ElevenLabsStream(self._transport, LANGUAGE_CODES[config.language], bool(config.diarization), self._options, self._sleep)


class _ElevenLabsStream:
    """Collects the whole recording, then makes ONE request at ``finish``. Nothing is sent before that, and nothing is kept after."""

    def __init__(self, transport: ElevenLabsTransport, language_code: Optional[str], diarize: bool, options: ElevenLabsOptions, sleep: Sleep) -> None:
        self._transport = transport
        self._language = language_code
        self._diarize = diarize
        self._options = options
        self._sleep = sleep
        self._buffer = bytearray()
        self._last_seq = 0
        self._done = False
        self._counts: Dict[str, int] = {}

    def progress(self) -> Dict[str, int]:
        return dict(self._counts)

    async def send(self, chunk: AudioChunk) -> None:
        if self._done:
            raise SttFailure("stream_closed")

        data = chunk.data

        if not isinstance(data, (bytes, bytearray)) or not 0 < len(data) <= MAX_AUDIO_CHUNK_BYTES or len(data) % BYTES_PER_SAMPLE:
            raise SttFailure("bad_audio_chunk")

        if chunk.seq != self._last_seq + 1:
            raise SttFailure("chunk_out_of_order")

        if len(self._buffer) + len(data) > MAX_RECORDING_BYTES:
            raise SttFailure("recording_too_long")

        self._last_seq = chunk.seq
        self._buffer.extend(data)

    async def poll(self) -> List[SttResult]:
        if self._done:
            raise SttFailure("stream_closed")

        return []                                                            # nothing is ready until the whole recording has been sent

    async def finish(self) -> List[SttResult]:
        if self._done:
            raise SttFailure("stream_closed")

        audio, self._buffer = bytes(self._buffer), bytearray()
        self._done = True

        if not audio:
            return []

        audio_ms = len(audio) * 1000 // (SAMPLE_RATE_HZ * BYTES_PER_SAMPLE)
        self._counts = {"audio_ms": audio_ms, "provider_calls": 0}
        body = await self._post(wav_from_pcm(audio), form_fields(self._language, self._diarize, self._options), audio_ms)

        return results_from_reply(body, diarized=self._diarize, audio_ms=audio_ms)

    async def abort(self) -> None:
        self._done = True
        self._buffer = bytearray()

    async def _post(self, wav: bytes, fields: Mapping[str, str], audio_ms: int) -> Mapping[str, Any]:
        """One request, repeated after a rate limit, a server error or a timeout (a growing pause, ``MAX_ATTEMPTS`` tries). Anything else, or the last failure, is an
        ``SttFailure`` with a short code, its layer and a few numbers (attempts, last status, request size, audio length): never text, audio or a credential."""

        failure, status, attempts = "stt_failure", None, 0

        def failed(code: str) -> SttFailure:
            seen = getattr(self._transport, "last_attempt", None)
            extra = dict(seen) if isinstance(seen, Mapping) else {}

            return SttFailure(code, detail={"stage": "reply", **extra, "attempts": attempts, "last_status": status, "request_bytes": len(wav), "audio_ms": audio_ms})

        for attempt in range(MAX_ATTEMPTS):
            if attempt:
                await self._sleep(1.0 * (2 ** (attempt - 1)))

            attempts += 1
            self._counts["provider_calls"] = attempts

            try:
                reply = await self._transport.transcribe(wav, fields)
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
