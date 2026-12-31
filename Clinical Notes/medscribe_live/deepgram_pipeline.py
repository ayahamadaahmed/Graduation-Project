"""The Clinical Notes speech pipeline with Deepgram recognising the words: the SAME pipeline as with Hamsa, only the recogniser of each piece changes.

    recording (16 kHz) -> speech found here -> voices grouped here -> each final piece, once -> Deepgram pre-recorded STT (text) -> words

The speech finder, the speaker grouping (``medscribe_live.sherpa_engine``), the cuts where the voice changes (fix 4, fix 5), the context and the silence
padding, and the one-pass recognition of the consultation page are those of ``medscribe.adapters.local_stt``, unchanged. Only the language CODE of the
code-switching mode differs from Hamsa's (``mixed`` instead of None, so Deepgram can send it as ``language=multi``): the pieces and their bytes are the same. So a transcript made with Deepgram
and one made with Hamsa come from the same pieces of audio and can be compared line by line.

Privacy. Deepgram is an external provider: every piece of speech leaves this computer. Nothing is sent while the privacy gate of
``medscribe.adapters.deepgram_stt`` is closed (the adapter asks it every time a recording starts, and the transcriber asks it again before every request).
There is no fallback: when Deepgram cannot be used the session says so and the recording is kept; no other recogniser is substituted.
"""

from __future__ import annotations

import asyncio
from typing import Any, Callable, Optional

from medscribe.adapters.deepgram_stt import LANGUAGE_CODES, NOTES, SEGMENT_MAX_MS, DeepgramOptions, DeepgramSegmentTranscriber, DeepgramSettings, DeepgramTransport
from medscribe.adapters.energy_segmenter import EnergySpeechSegmenter
from medscribe.adapters.local_stt import LocalSpeechToText, SegmenterFactory
from medscribe.ports.diarization import DiarizationPort

CALL_WAIT_SECONDS = 300.0            # one step may recognise several pieces, each possibly retried (as with Hamsa)


def build_deepgram_stt(
    *,
    settings: DeepgramSettings,
    transport: Optional[DeepgramTransport],
    options: DeepgramOptions = DeepgramOptions(),
    segmenter_factory: Optional[SegmenterFactory] = None,
    diarizer: Optional[DiarizationPort] = None,
    segmenter_name: Optional[str] = None,
    sleep: Callable[[float], Any] = asyncio.sleep,
    segment_ms: int = SEGMENT_MAX_MS,
) -> LocalSpeechToText:
    """Deepgram for the words, a local speech finder, and a local diarizer if one is given. Built whether or not the privacy gate is open; while it is closed
    ``open_stream`` raises ``SttUnavailable`` and ``closed_because()`` says why."""

    if not 3_000 <= segment_ms <= 14_000:
        raise ValueError("segment_ms is between 3 and 14 seconds")

    transcriber = DeepgramSegmentTranscriber(settings, transport=transport, options=options, sleep=sleep)
    factory = segmenter_factory or (lambda: EnergySpeechSegmenter(max_span_ms=segment_ms))
    finder = segmenter_name or ("pause finder by loudness (no model installed)" if segmenter_factory is None else "voice-activity detector")

    return LocalSpeechToText(
        transcriber=transcriber,
        segmenter_factory=factory,
        diarizer=diarizer,
        call_timeout_seconds=CALL_WAIT_SECONDS,
        provider="deepgram",
        deployment="external",
        lead_notes=(*NOTES, f"Stretches are found on this computer by a {finder}."),
        gate=transcriber.closed_because,
        max_span_ms=segment_ms,
        language_codes=LANGUAGE_CODES,              # the code-switching mode is its own code for Deepgram (language=multi); Auto stays Arabic
    )
