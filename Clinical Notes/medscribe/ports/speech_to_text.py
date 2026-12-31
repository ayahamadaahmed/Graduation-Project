"""The speech-to-text port: what the voice service needs from any recognition provider, and nothing about any particular one.

Streaming works in two moves a caller can repeat for as long as the consultation lasts:

    stream = await port.open_stream(config)      # once per session
    await stream.send(chunk)                     # audio in, in order
    results = await stream.poll()                # whatever recognition is ready (final and partial), possibly nothing
    results = await stream.finish()              # the recording is over: everything still pending
    await stream.abort()                         # the session was cancelled or failed: drop everything

Rules every provider adapter must keep (the voice service relies on them and the tests of ``RecordingSpeechToText`` demonstrate them):

* ``poll`` and ``finish`` never block waiting for more audio;
* a ``final`` result is never revised later (a provider that revises must withhold the result until it is stable);
* a ``partial`` result is only ever shown, never stored or used;
* the adapter never logs or keeps audio, and never keeps recognised text after it has been returned;
* anything wrong raises ``SttUnavailable`` (the provider cannot be used at all: nothing was sent) or ``SttFailure`` (it broke while in use).

Everything that comes back is UNTRUSTED. The voice service checks every result before it becomes part of a transcript.

Three kinds of adapter exist, and ``deployment`` says which one a port is (a page shows it as LOCAL, LIVE or SIMULATED):

* ``local``: recognition runs on this computer, no audio leaves it (``LocalSpeechToText``, ``medscribe/adapters/local_stt.py``);
* ``external``: the audio is sent to a provider (``HamsaSpeechToText``, a CLOSED boundary that refuses every call until a verified provider contract
  exists, ``medscribe/adapters/hamsa_stt.py``);
* ``simulated``: nothing is recognised; a script is replayed (``RecordingSpeechToText`` and the demo's ``DemoSyntheticStt``). Tests only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List, Optional, Protocol, Tuple

from medscribe.domain.base import DomainModel
from medscribe.domain.enums import ArabicDialect, Language
from pydantic import Field

MAX_AUDIO_CHUNK_BYTES = 256 * 1024
DEFAULT_SAMPLE_RATE_HZ = 16_000
SUPPORTED_ENCODINGS = frozenset({"pcm_s16le"})
MAX_CALL_TIMEOUT_SECONDS = 900.0


class SttUnavailable(Exception):
    """The provider cannot be used (not enabled, not configured, no verified contract). Nothing was sent anywhere."""


# Which LAYER of the pipeline a failure code belongs to. A person reading "integration_failed" learns nothing; a layer says where to look. The layers are
# the ones the failure could come from: the audio the service holds, the speech finding on this computer, the connection to the provider, its
# authentication, its answer, or this service's own limits.
LAYER_BY_CODE = {
    "bad_audio_chunk": "audio_validation",
    "chunk_out_of_order": "audio_validation",
    "recording_too_long": "audio_validation",
    "stream_closed": "audio_validation",
    "vad_failed": "segmentation",
    "stt_auth_failed": "provider_authentication",
    "stt_account_blocked": "provider_authentication",
    "stt_bad_request": "provider_request",
    "stt_rate_limited": "provider_rate_limit",
    "stt_timeout": "provider_timeout",
    "stt_unreachable": "provider_connection",
    "stt_bad_response": "provider_response",
    "stt_provider_error": "provider_error",
    "stt_payload_rejected": "provider_request_size",
    "recognition_failed": "recogniser_internal",
    "stt_failure": "unclassified",
}
DETAIL_KEYS = frozenset({
    "attempts", "last_status", "stage", "close_code", "request_bytes", "audio_ms", "position_ms", "stretch_no", "stretches", "split_depth", "provider_calls",
    "waited_ms", "control_messages", "ignored_messages", "ignored_types", "sent_bytes", "outcome",
})


def layer_of(code: str) -> str:
    return LAYER_BY_CODE.get(code, "unclassified")


def safe_detail(raw: Optional[dict]) -> dict:
    """Only whitelisted keys with short plain values: numbers, booleans, short words. Never a text, an address, a header or a key, whatever was passed."""

    out: dict = {}

    for name, value in (raw or {}).items():
        if name not in DETAIL_KEYS:
            continue

        if isinstance(value, bool) or isinstance(value, (int, float)):
            out[name] = value
        elif isinstance(value, str) and re.fullmatch(r"[a-z0-9_]{1,32}", value):
            out[name] = value
        elif isinstance(value, (list, tuple)) and all(isinstance(v, str) and re.fullmatch(r"[a-z0-9_]{1,24}", v) for v in value) and len(value) <= 8:
            out[name] = list(value)

    return out


class SttFailure(Exception):
    """The provider failed while a stream was in use. ``code`` is a short machine-readable reason with no transcript text in it. ``layer`` says which part of
    the pipeline failed and ``detail`` holds a few numbers about it (how many attempts, which stretch, how many bytes were sent): never audio, text, an address
    or a credential (``safe_detail`` drops everything that is not a number or a short word)."""

    def __init__(self, code: str = "stt_failure", *, layer: Optional[str] = None, detail: Optional[dict] = None) -> None:
        super().__init__(code)
        self.code = code
        self.layer = layer or layer_of(code)
        self.detail: dict = safe_detail(detail)

    def add_detail(self, **more: object) -> "SttFailure":
        self.detail.update(safe_detail(more))

        return self


@dataclass(frozen=True)
class StreamConfig:
    """What the provider is told about a stream. Nothing identifying: ``session_ref`` is an opaque id, never a patient or doctor reference.

    ``reference_embedding``/``reference_model_name`` (Phase 1, item 3: "persistent doctor voice enrollment") are the
    doctor's OWN enrolled voiceprint, given together or not at all, for an adapter that can compare a diarized
    label to it to use -- this is a short numeric vector, meaningless outside the model that made it, never raw
    audio. An adapter that cannot compare (every network provider; a local engine with no reference loaded) simply
    ignores both fields: nothing here is required of any adapter, and a stream opened without them behaves exactly
    as it always did."""

    session_ref: str
    language: Language = Language.AUTO
    dialect_hint: Optional[ArabicDialect] = None
    diarization: bool = True
    sample_rate_hz: int = DEFAULT_SAMPLE_RATE_HZ
    encoding: str = "pcm_s16le"
    reference_embedding: Optional[Tuple[float, ...]] = None
    reference_model_name: Optional[str] = None


@dataclass(frozen=True)
class AudioChunk:
    """A piece of audio in order. The bytes are kept out of ``repr`` so they cannot reach a log through it."""

    seq: int
    data: bytes = field(repr=False)


@dataclass(frozen=True)
class SttCapabilities:
    """What a provider's documented interface can do, stated so that nothing is assumed. An adapter that declares these lets the voice service refuse
    a request the provider cannot serve (a language mode it does not support) BEFORE any audio is sent, and lets a page say so in plain words.

    ``languages`` are the session languages the provider is documented to serve (``ar``, ``en``, ``mixed``, ``auto``). ``timestamps`` says what the
    start and end times of a segment are: ``none`` (the provider reports none: the times are then only the bounds of the audio window the adapter
    sent, never word or utterance times), ``audio_window`` (that), ``utterance`` (the provider reports them) or ``synthetic`` (invented by a test
    adapter), ``segment`` (the bounds of a stretch of speech the adapter found in the audio: real positions in the recording, not word times).
    ``call_timeout_seconds`` is how long one call (send, poll, finish) may take: a provider that recognises on this computer needs longer than a
    network call; the voice service waits for the larger of this and its own default, up to ``MAX_CALL_TIMEOUT_SECONDS``. ``diarization`` and ``confidence`` say whether the provider reports speaker labels and a confidence score; when they are False no
    segment carries one and the doctor must confirm every role.
    """

    languages: tuple[str, ...]
    diarization: bool = False
    confidence: bool = False
    timestamps: str = "none"
    partials: bool = False
    notes: tuple[str, ...] = ()
    call_timeout_seconds: Optional[float] = None


class SttResult(DomainModel):
    """One recognition result as a provider reports it. ``is_final=False`` results are partial and are never stored."""

    is_final: bool
    text: str = Field(repr=False)
    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)
    confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    speaker_label: Optional[str] = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,64}$")
    language: Optional[Language] = None
    result_id: Optional[str] = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9_\-.:]+$")


@dataclass(frozen=True)
class SttReferenceMatch:
    """What a stream found when ``StreamConfig.reference_embedding`` was given and the stream could compare it --
    a PORT-level result, exactly like ``SttResult``: the voice service turns this into a
    ``medscribe.domain.voice.ReferenceMatch`` the same way it turns an ``SttResult`` into a ``VoiceSegment``,
    rather than any adapter building a domain object itself. ``label`` is ``None`` exactly when ``matched`` is
    False (nothing here forces a guess)."""

    matched: bool
    label: Optional[str]
    similarity: float
    margin: float
    model_name: str


class SttStream(Protocol):

    async def send(self, chunk: AudioChunk) -> None:
        ...

    async def poll(self) -> List[SttResult]:
        ...

    async def finish(self) -> List[SttResult]:
        ...

    async def abort(self) -> None:
        ...

    # Optional: a stream MAY also expose ``reference_match`` (an ``SttReferenceMatch``), set once ``finish()`` has
    # run, when ``StreamConfig.reference_embedding`` was given and the stream was able to compare it. A stream
    # that does not expose this -- which is every stream, unless both a reference was given AND the underlying
    # engine can compare one -- is read as "nothing to report", the same way ``capabilities_of`` treats an
    # adapter that declares no ``capabilities`` at all: read it with ``getattr(stream, "reference_match", None)``.


class SpeechToTextPort(Protocol):

    @property
    def provider_name(self) -> str:
        """A short name for provenance (``recording``, ``hamsa``)."""
        ...

    @property
    def model_name(self) -> Optional[str]:
        ...

    @property
    def synthetic(self) -> bool:
        """True for an adapter that produces scripted test output, never a real recognition."""
        ...

    # Optional: an adapter MAY also expose ``capabilities`` (an ``SttCapabilities``). One that does not is treated as serving every language mode,
    # which is how the adapters written before this existed behave; read it with ``capabilities_of``.

    async def open_stream(self, config: StreamConfig) -> SttStream:
        ...


def capabilities_of(port: object) -> Optional[SttCapabilities]:
    """The capabilities an adapter declares, or None when it declares none."""

    declared = getattr(port, "capabilities", None)

    return declared if isinstance(declared, SttCapabilities) else None
