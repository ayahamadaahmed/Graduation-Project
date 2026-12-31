"""A speech finder that needs nothing installed: it cuts a recording at pauses by the loudness of 30 ms frames. Standard library only.

It exists so the Hamsa workflow does not depend on a local model just to know where one sentence ends and the next begins. It is cruder than a trained
voice-activity detector (``medscribe_live.sherpa_engine.SherpaVad``, which is used when its model is installed): it hears loudness, not speech, so a
loud non-speech sound can be taken for speech and a very quiet voice can be missed. What it does NOT do is recognise anything or decide who is speaking.

Rules, so that nothing is lost or invented:

* the noise floor is tracked from the recording itself (it falls quickly, rises slowly) and a frame counts as voiced when it is clearly above it;
* a stretch of speech starts after three voiced frames and ends after about half a second of quiet, so ordinary pauses inside a sentence do not cut it;
* no stretch is longer than ``max_span_ms``: a longer one is cut at its quietest frame in the last three seconds (a request to a recogniser takes only so
  much audio), never in the middle of loud speech when a quieter place exists;
* stretches are reported as (start_ms, end_ms) from the start of the recording, with a little lead and tail so that the first and last sounds are not clipped.
"""

from __future__ import annotations

import math
from array import array
from typing import List, Optional, Tuple

SAMPLE_RATE_HZ = 16_000
FRAME_SAMPLES = 480                       # 30 ms
FRAME_MS = 30
START_FRAMES = 3                          # voiced frames in a row that start a stretch
END_QUIET_MS = 510                        # quiet this long ends a stretch
LEAD_MS = 90
TAIL_MS = 150
MIN_SPEECH_MS = 210                       # from the first voiced frame to the last: shorter is a click or a cough, not speech
MIN_RMS = 250.0                           # never call a frame voiced below this (16-bit scale), whatever the floor
FLOOR_RATIO = 3.5
CUT_WINDOW_MS = 3_000


class EnergySpeechSegmenter:
    """One per recording. ``accept`` takes the audio as it arrives and returns the stretches of speech that have ended."""

    def __init__(self, *, max_span_ms: int = 14_000) -> None:
        if not 3_000 <= max_span_ms <= 60_000:
            raise ValueError("max_span_ms is between 3 and 60 seconds")

        self._max = max_span_ms
        self._carry = b""
        self._frame = 0                            # index of the next frame to be judged
        self._floor: Optional[float] = None
        self._voiced_run = 0
        self._quiet_run = 0
        self._open: Optional[int] = None           # frame where the open stretch starts
        self._energies: List[float] = []           # rms of each frame of the open stretch
        self._last_voiced = -1

    @staticmethod
    def _rms(frame: array) -> float:
        return math.sqrt(sum(x * x for x in frame) / len(frame))

    def _voiced(self, rms: float) -> bool:
        if self._floor is None:
            self._floor = rms
        elif rms < self._floor:
            self._floor = 0.5 * self._floor + 0.5 * rms
        else:
            self._floor += (rms - self._floor) * 0.002

        return rms > max(MIN_RMS, FLOOR_RATIO * max(self._floor, 5.0))

    def _span(self, first: int, last: int) -> Optional[Tuple[int, int]]:
        if (last - first + 1) * FRAME_MS < MIN_SPEECH_MS:
            return None

        return max(first * FRAME_MS - LEAD_MS, 0), (last + 1) * FRAME_MS + TAIL_MS

    def accept(self, pcm_s16le: bytes) -> List[Tuple[int, int]]:
        data = self._carry + pcm_s16le
        whole = len(data) // (FRAME_SAMPLES * 2) * FRAME_SAMPLES * 2
        self._carry = data[whole:]
        samples = array("h")
        samples.frombytes(data[:whole])
        out: List[Tuple[int, int]] = []

        for offset in range(0, len(samples), FRAME_SAMPLES):
            rms = self._rms(samples[offset:offset + FRAME_SAMPLES])
            voiced = self._voiced(rms)
            index = self._frame
            self._frame += 1

            if self._open is None:
                self._voiced_run = self._voiced_run + 1 if voiced else 0

                if self._voiced_run >= START_FRAMES:
                    self._open = index - START_FRAMES + 1
                    self._last_voiced = index
                    self._quiet_run = 0
                    self._voiced_run = 0
                    self._energies = []

                continue

            self._energies.append(rms)

            if voiced:
                self._last_voiced = index
                self._quiet_run = 0
            else:
                self._quiet_run += 1

            if self._quiet_run * FRAME_MS >= END_QUIET_MS:
                found = self._span(self._open, self._last_voiced)
                self._open, self._quiet_run, self._energies = None, 0, []

                if found:
                    out.append(found)

                continue

            if (index - self._open + 1) * FRAME_MS >= self._max:
                # too long for one request: cut at the quietest frame of the last few seconds
                tail = CUT_WINDOW_MS // FRAME_MS
                base = len(self._energies) - tail
                window = self._energies[max(base, 0):]
                cut = max(base, 0) + min(range(len(window)), key=lambda i: window[i]) + self._open
                found = self._span(self._open, cut)

                if found:
                    out.append(found)

                self._energies = self._energies[cut - self._open + 1:]
                self._open = cut + 1
                self._last_voiced = index

        return out

    def flush(self) -> List[Tuple[int, int]]:
        found = None

        if self._open is not None:
            found = self._span(self._open, self._last_voiced)

        self._open, self._energies, self._carry = None, [], b""

        return [found] if found else []
