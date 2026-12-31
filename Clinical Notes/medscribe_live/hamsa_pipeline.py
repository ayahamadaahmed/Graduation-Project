"""The Clinical Notes speech pipeline: Hamsa recognises the words, this computer finds the pauses and (optionally) tells the voices apart.

    browser microphone -> recording (16 kHz) -> pauses found here -> each stretch of speech -> Hamsa WebSocket STT (text) -> words
                                            \\-> voices grouped here from the audio alone ---------------------> speaker labels (groups, not roles)

Why two parts. Hamsa's realtime WebSocket answers with TEXT ONLY: no speaker labels, no timings, no confidence (the project's own phone gateway receives the
same plain string). Hamsa documents speaker diarization and word timestamps for its batch transcription only, which takes a URL to a file and so cannot be
used for a recording that is still in the browser. So the voices are grouped by a SEPARATE component that hears the audio on this computer
(``medscribe_live.sherpa_engine.SherpaDiarizer``, speaker embeddings: it recognises no words) and the doctor confirms who each group is.

Privacy. Hamsa is an external provider: every stretch of speech leaves this computer. Nothing is sent while the privacy gate of
``medscribe.adapters.hamsa_stt`` is closed (the adapter asks the gate every time a recording starts, and the transcriber asks it again before every request).
There is no fallback: when Hamsa cannot be used the voice session says so and the recording is kept for the doctor to send again; no other recogniser and
no prepared transcript is substituted.
"""

from __future__ import annotations

import asyncio
from typing import Any, Callable, Optional

from medscribe.adapters.energy_segmenter import EnergySpeechSegmenter
from medscribe.adapters.hamsa_stt import SEGMENT_MAX_MS, HamsaOptions, HamsaSegmentTranscriber, HamsaSettings, HamsaTransport
from medscribe.adapters.local_stt import LocalSpeechToText, SegmenterFactory
from medscribe.ports.diarization import DiarizationPort

CALL_WAIT_SECONDS = 300.0            # one call may recognise several stretches, each possibly retried


def build_hamsa_stt(
    *,
    settings: HamsaSettings,
    transport: Optional[HamsaTransport],
    options: HamsaOptions = HamsaOptions(),
    segmenter_factory: Optional[SegmenterFactory] = None,
    diarizer: Optional[DiarizationPort] = None,
    segmenter_name: Optional[str] = None,
    sleep: Callable[[float], Any] = asyncio.sleep,
    segment_ms: int = SEGMENT_MAX_MS,
    pace_seconds: float = 0.0,
) -> LocalSpeechToText:
    """The Clinical Notes recogniser: Hamsa for the words, a local speech finder, and a local diarizer if one is given. It is built whether or not the privacy
    gate is open; while it is closed ``open_stream`` raises ``SttUnavailable`` and ``closed_because()`` says why."""

    if not 3_000 <= segment_ms <= 14_000:
        raise ValueError("segment_ms is between 3 and 14 seconds")

    transcriber = HamsaSegmentTranscriber(settings, transport=transport, options=options, sleep=sleep, pace_seconds=pace_seconds)
    factory = segmenter_factory or (lambda: EnergySpeechSegmenter(max_span_ms=segment_ms))
    finder = segmenter_name or ("pause finder by loudness (no model installed)" if segmenter_factory is None else "voice-activity detector")
    notes = (
        "The words are recognised by Hamsa (an EXTERNAL provider): each stretch of speech is sent to it on its own. Use synthetic audio only until external audio "
        "processing has been authorised and the data-processing terms and consent basis are verified.",
        f"Stretches are found on this computer by a {finder}.",
        "Arabic or English per request; Auto/Mixed is sent as Arabic and how English words inside Arabic speech are written is UNTESTED against the live service.",
        "No Egyptian-dialect setting: Egyptian Arabic is sent as Arabic, as the project's phone gateway does. Check the text.",
        "No confidence score: every segment is reported as unknown confidence for the doctor to check.",
        "Segment times are the start and end of each stretch of speech found in the recording, not word times (Hamsa's realtime answer has no timings).",
    )

    return LocalSpeechToText(
        transcriber=transcriber,
        segmenter_factory=factory,
        diarizer=diarizer,
        call_timeout_seconds=CALL_WAIT_SECONDS,
        provider="hamsa",
        deployment="external",
        lead_notes=notes,
        gate=transcriber.closed_because,
        max_span_ms=segment_ms,
    )
