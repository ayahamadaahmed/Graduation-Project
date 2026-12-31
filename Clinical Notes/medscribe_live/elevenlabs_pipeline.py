"""The Clinical Notes speech pipeline with ElevenLabs Scribe v2 recognising the words of each piece: the SAME pipeline as with Hamsa and Deepgram.

    recording (16 kHz) -> speech found here -> voices grouped here -> each final piece, once -> ElevenLabs batch STT (text) -> words

The speech finder, the speaker grouping (``medscribe_live.sherpa_engine``), the enrolled-voice match, the cuts where the voice changes (fix 4, fix 5), the
context and the silence padding, and the one-pass recognition are those of ``medscribe.adapters.local_stt``, unchanged, with the same language codes as
Hamsa (the code-switching mode and Auto send no language to ElevenLabs). So the three providers are compared on byte-identical pieces of audio.

Privacy. ElevenLabs is an external provider: every piece of speech leaves this computer. Nothing is sent while the privacy gate of
``medscribe.adapters.elevenlabs_stt`` is closed. There is no fallback: when ElevenLabs cannot be used the session says so and the recording is kept.
"""

from __future__ import annotations

import asyncio
from typing import Any, Callable, Optional

from medscribe.adapters.elevenlabs_pieces import NOTES, SEGMENT_MAX_MS, ElevenLabsPieceOptions, ElevenLabsSegmentTranscriber
from medscribe.adapters.elevenlabs_stt import ElevenLabsSettings, ElevenLabsTransport
from medscribe.adapters.energy_segmenter import EnergySpeechSegmenter
from medscribe.adapters.local_stt import LocalSpeechToText, SegmenterFactory
from medscribe.ports.diarization import DiarizationPort

CALL_WAIT_SECONDS = 300.0            # one step may recognise several pieces, each possibly retried (as with Hamsa and Deepgram)


def build_elevenlabs_pieces_stt(
    *,
    settings: ElevenLabsSettings,
    transport: Optional[ElevenLabsTransport],
    options: ElevenLabsPieceOptions = ElevenLabsPieceOptions(),
    segmenter_factory: Optional[SegmenterFactory] = None,
    diarizer: Optional[DiarizationPort] = None,
    segmenter_name: Optional[str] = None,
    sleep: Callable[[float], Any] = asyncio.sleep,
    segment_ms: int = SEGMENT_MAX_MS,
) -> LocalSpeechToText:
    """ElevenLabs for the words, a local speech finder, and a local diarizer if one is given. Built whether or not the privacy gate is open; while it is
    closed ``open_stream`` raises ``SttUnavailable`` and ``closed_because()`` says why."""

    if not 3_000 <= segment_ms <= 14_000:
        raise ValueError("segment_ms is between 3 and 14 seconds")

    transcriber = ElevenLabsSegmentTranscriber(settings, transport=transport, options=options, sleep=sleep)
    factory = segmenter_factory or (lambda: EnergySpeechSegmenter(max_span_ms=segment_ms))
    finder = segmenter_name or ("pause finder by loudness (no model installed)" if segmenter_factory is None else "voice-activity detector")

    return LocalSpeechToText(
        transcriber=transcriber,
        segmenter_factory=factory,
        diarizer=diarizer,
        call_timeout_seconds=CALL_WAIT_SECONDS,
        provider="elevenlabs",
        deployment="external",
        lead_notes=(*NOTES, f"Stretches are found on this computer by a {finder}."),
        gate=transcriber.closed_because,
        max_span_ms=segment_ms,
    )
