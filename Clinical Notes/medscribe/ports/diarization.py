"""The speaker-separation port: who spoke when, from the audio alone. It is separate from speech-to-text on purpose.

Speech-to-text turns audio into text. Diarization finds where one voice stops and another starts and groups the stretches that sound like the same
voice. Neither of them says WHO anyone is: a label such as ``speaker_0`` is a group of similar-sounding stretches, never a role. Whether a voice is
the doctor, the patient or somebody else is the doctor's decision, made on the transcript review page, and nothing here guesses it.

Rules every diarizer must keep:

* it works only from the audio it is given: no text, no patient, no prior conversation, and no assumption about how many people took part or who
  speaks first;
* it reports only what it found. When it found no voice, or cannot tell, it returns nothing, and the caller shows the speaker as UNKNOWN. A label,
  a start or an end that the audio does not support is never made up, and a score it does not produce is never reported;
* labels are stable inside one recording and mean nothing outside it;
* the audio is only in memory for the call: nothing is written, logged or sent anywhere. A diarizer is either ``local`` (on this computer) or it
  is not allowed in this product without the same verification a speech-to-text provider needs;
* a failure raises ``DiarizationFailure`` with a short code and never audio or text.

The audio is 16-bit signed little-endian mono PCM, like everything else in the voice workflow.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Protocol, Sequence, Tuple


class DiarizationFailure(Exception):
    """The diarizer could not process the audio. ``code`` is a short reason with no audio or text in it."""

    def __init__(self, code: str = "diarization_failed") -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class SpeakerTurn:
    """One stretch in which one voice was found. Times are positions in the recording, in milliseconds from its start."""

    start_ms: int
    end_ms: int
    label: str


# The edges of a segment (automatic speaker resolution: two voices joined in one line): its first and last EDGE_MS, or its two halves when it is
# shorter than 2 * EDGE_MS; not measured below EDGE_MIN_SEGMENT_MS.
EDGE_MS = 1_000
EDGE_MIN_SEGMENT_MS = 1_200


@dataclass(frozen=True)
class SegmentVoiceEvidence:
    """Automatic speaker resolution: how ONE segment of the transcript sounds, measured from its own audio while the audio still exists. Numbers only:
    no audio, no text, no voiceprint. A similarity is a cosine similarity of speaker embeddings (the diarizer's own model), None when it could not be
    measured (too little audio of the segment's own, or no profile to compare with).

    * ``doctor``: to the doctor's voice IN THIS CONSULTATION -- the turns of the label the enrolled reference identified (``doctor_label``);
    * ``patient``: to a TEMPORARY patient profile -- the reliable longer utterances of the one other voice of the recording (``patient_label``), kept
      only for this measurement and never stored;
    * ``reference``: to the doctor's enrolled voiceprint itself;
    * ``overlap``: the diarized turns overlapping the segment, as (label, share of the segment), largest first -- the neighbouring diarization
      information. It describes the audio; it decides nothing."""

    start_ms: int
    end_ms: int
    measured_ms: int
    doctor: Optional[float]
    patient: Optional[float]
    reference: Optional[float]
    overlap: Tuple[Tuple[str, float], ...] = ()
    doctor_label: Optional[str] = None
    patient_label: Optional[str] = None
    # the first and the last EDGE_MS of a longer segment, measured the same way: (doctor, patient). A segment whose edge sounds like the OTHER voice
    # probably holds both speakers (a short answer or question the speaker grouping joined to the other person's line)
    head: Optional[Tuple[Optional[float], Optional[float]]] = None
    tail: Optional[Tuple[Optional[float], Optional[float]]] = None


@dataclass(frozen=True)
class DiarizationInfo:
    """What a diarizer says about itself, for provenance and for a page: names only."""

    name: str
    model: Optional[str] = None
    deployment: str = "local"


class DiarizationPort(Protocol):

    @property
    def info(self) -> DiarizationInfo:
        ...

    def diarize(self, pcm_s16le: bytes, sample_rate_hz: int) -> Sequence[SpeakerTurn]:
        """The speaker turns of the whole recording, in order of start, labelled ``speaker_0``, ``speaker_1`` ... in order of first appearance.
        Blocking and CPU-bound: a caller inside an event loop runs it in a thread."""
        ...
