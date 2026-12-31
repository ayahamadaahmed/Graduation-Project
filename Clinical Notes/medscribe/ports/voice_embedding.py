"""The voice-embedding port: describe ONE clip of ONE known voice as a short numeric vector, for later comparison.

Phase 1, item 3 ("persistent one-time doctor voice enrollment"). This is deliberately a NARROWER, SEPARATE port from
``diarization.py``: diarizing finds and groups unknown voices inside a multi-speaker recording; embedding here just
describes a single, already-isolated clip of ONE voice (the doctor's own enrollment phrase). Keeping the two apart
means enrollment never needs the live multi-speaker streaming machinery (``medscribe/adapters/local_stt.py``) at
all, and nothing about the existing recording/transcription pipeline has to change for enrollment to exist.

Rules every embedder must keep (the same spirit as diarization.py's):

* it works only from the audio it is given: no text, no doctor, no other recording, and no comparison to anybody;
* the audio is only in memory for the call: nothing is written, logged or sent anywhere, and the clip itself is
  never returned or kept -- only the embedding (a vector of plain numbers, meaningless outside the model that made
  it) ever leaves this call;
* a clip with no clear single voice (silence, noise, too short) is refused with ``VoiceEmbeddingFailure``, never
  guessed into a vector;
* ``model_name`` is reported with every embedding it makes, because an embedding is only ever comparable to another
  one from the SAME model: the caller must refuse to compare two embeddings whose model_name differs;
* a failure raises ``VoiceEmbeddingFailure`` with a short code and never audio.

The audio is 16-bit signed little-endian mono PCM, like everything else in the voice workflow.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, Sequence

# Why an ENROLLMENT recording was refused (``VoiceEmbeddingFailure.code``). Short codes, no audio in any of them. The service turns
# each into a sentence for the doctor (medscribe/core/voice_reference_service.py).
NOT_ENOUGH_SPEECH = "not_enough_speech"      # too little clear speech once silence is trimmed
MULTIPLE_VOICES = "multiple_voices"          # more than one voice in a recording that must hold the doctor's voice alone
CLIPPED_AUDIO = "clipped_audio"              # the microphone level was so high that the recording is distorted


class VoiceEmbeddingFailure(Exception):
    """The embedder could not describe the clip. ``code`` is a short reason with no audio in it."""

    def __init__(self, code: str = "embedding_failed") -> None:
        super().__init__(code)
        self.code = code


class VoiceEmbeddingPort(Protocol):

    @property
    def model_name(self) -> str:
        """Names the model, so an embedding is never compared against one from a different model by mistake."""
        ...

    def embed(self, pcm_s16le: bytes, sample_rate_hz: int) -> Sequence[float]:
        """The clip's speaker embedding: a short vector of plain numbers, meaningless on its own, comparable only to
        another one this SAME embedder made. Blocking and CPU-bound: a caller inside an event loop runs it in a
        thread. Raises ``VoiceEmbeddingFailure`` if the clip is silent, too short, or has no one clear voice."""
        ...


@dataclass(frozen=True)
class EnrollmentScreen:
    """What an enrollment-quality check measured on a recording that PASSED it. Numbers only, never audio."""

    speech_seconds: float          # clear speech once silence is trimmed
    windows: int                   # how many stretches of that speech were compared with each other
    one_voice_similarity: float    # how alike the two most different groups of those stretches are (1.0 = one window group only)


class EnrollmentScreeningPort(Protocol):
    """Optional second capability of an embedder used for ENROLLMENT: refuse a recording that is not one person speaking
    clearly, before anything is embedded or stored. ``screen`` raises ``VoiceEmbeddingFailure`` with ``NOT_ENOUGH_SPEECH``,
    ``MULTIPLE_VOICES`` or ``CLIPPED_AUDIO`` (or ``unsupported_sample_rate`` / ``embedding_failed``) and returns what it measured
    otherwise. Blocking and CPU-bound, like ``embed``."""

    def screen(self, pcm_s16le: bytes, sample_rate_hz: int) -> EnrollmentScreen:
        ...
