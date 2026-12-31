"""The local engines, run on this computer through sherpa-onnx: a voice-activity detector and a speaker diarizer (these are what the Hamsa workflow uses,
see ``build_speaker_tools``), and Whisper (``build_local_stt``: RETAINED but NOT part of the intended workflow, which uses Hamsa for the words).

Nothing here touches the network. The model files are plain files in a folder the person chose (``scripts/fetch_local_stt_models.py`` downloads them
once, with pinned checksums, when asked to). The audio is only ever in memory. The libraries (``sherpa_onnx``, ``numpy``) are imported when an engine is
BUILT, so importing this module costs nothing and a computer without them gets a clear message from ``build_local_stt`` instead of a traceback.

What the engines are (read these before judging a transcript):

* recognition: OpenAI Whisper, converted to ONNX by the sherpa-onnx project, int8 weights, greedy decoding. Whisper is a general multilingual model.
  It is NOT trained for the Egyptian dialect in particular, it reports no confidence, and it can write fluent text for audio it did not understand;
  the doctor's review of the transcript is the safeguard, not the model;
* speech finding: the Silero voice-activity detector, which cuts the recording at pauses (at most 25 seconds per stretch, because Whisper reads
  30 seconds at a time);
* speaker grouping: a speaker-embedding model describes short windows of speech and the windows are grouped by similarity. It does not know how many
  people there are, and it does not know who anybody is.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from medscribe.adapters.local_stt import LocalSpeechToText, SpeechSegmenter, Transcription
from medscribe.ports.diarization import EDGE_MIN_SEGMENT_MS, EDGE_MS, DiarizationFailure, DiarizationInfo, SegmentVoiceEvidence, SpeakerTurn

WHISPER_SIZES = ("tiny", "base", "small", "medium")
SAMPLE_RATE_HZ = 16_000
WINDOW = 512

VAD_FILE = "silero_vad.onnx"
THRESHOLDS = {"nemo_en_titanet_small.onnx": 0.5, "wespeaker_en_voxceleb_resnet34.onnx": 0.65}
EMBEDDING_FILES = ("nemo_en_titanet_small.onnx", "wespeaker_en_voxceleb_resnet34.onnx")


class LocalEngineUnavailable(Exception):
    """A part of the local engine is missing. ``missing`` is a list of plain sentences naming it (never a secret: there are none here)."""

    def __init__(self, missing: Sequence[str]) -> None:
        super().__init__("; ".join(missing))
        self.missing = list(missing)


@dataclass(frozen=True)
class ModelFiles:
    whisper_size: str
    encoder: Path
    decoder: Path
    tokens: Path
    vad: Path
    embedding: Optional[Path] = None

    @classmethod
    def speaker_only(cls, vad: Path, embedding: Optional[Path]) -> "ModelFiles":
        """The files of the speaker tools: no speech model at all (the whisper fields are placeholders that nothing reads)."""

        return cls("", vad, vad, vad, vad, embedding)


def whisper_dir_name(size: str) -> str:
    return f"sherpa-onnx-whisper-{size}"


def locate(root: Path, size: str, *, diarization: bool) -> Tuple[Optional[ModelFiles], List[str]]:
    """Find the model files under ``root``. Returns (files, []) or (None, the sentences naming what is missing)."""

    missing: List[str] = []

    if size not in WHISPER_SIZES:
        return None, [f"The speech model size '{size}' is not one of {', '.join(WHISPER_SIZES)}."]

    if not root.is_dir():
        return None, [f"The model folder '{root}' does not exist. Run: python scripts/fetch_local_stt_models.py --dest \"{root}\""]

    folder = root / whisper_dir_name(size)
    encoder, decoder, tokens = (folder / f"{size}-encoder.int8.onnx", folder / f"{size}-decoder.int8.onnx", folder / f"{size}-tokens.txt")

    for path in (encoder, decoder, tokens):
        if not path.is_file():
            missing.append(f"Whisper {size} file '{path.name}' is not in '{folder}'.")

    vad = root / VAD_FILE

    if not vad.is_file():
        missing.append(f"The voice-activity model '{VAD_FILE}' is not in '{root}'.")

    embedding = next((p for n in EMBEDDING_FILES if (p := root / n).is_file()), None)

    if diarization and embedding is None:
        missing.append(f"No speaker-embedding model ({' or '.join(EMBEDDING_FILES)}) is in '{root}'.")

    if missing:
        return None, missing + [f"Run: python scripts/fetch_local_stt_models.py --dest \"{root}\" --with-whisper {size}"]

    return ModelFiles(size, encoder, decoder, tokens, vad, embedding if diarization else None), []


def locate_speaker_tools(root: Path, *, diarization: bool) -> Tuple[Optional[ModelFiles], List[str]]:
    """The voice-activity model and (when speakers are wanted) the speaker-embedding model under ``root``. No speech model is looked for."""

    if not root.is_dir():
        return None, [f"The model folder '{root}' does not exist. Run: python scripts/fetch_local_stt_models.py --dest \"{root}\""]

    missing: List[str] = []
    vad = root / VAD_FILE

    if not vad.is_file():
        missing.append(f"The voice-activity model '{VAD_FILE}' is not in '{root}'.")

    embedding = next((p for n in EMBEDDING_FILES if (p := root / n).is_file()), None)

    if diarization and embedding is None:
        missing.append(f"No speaker-embedding model ({' or '.join(EMBEDDING_FILES)}) is in '{root}'.")

    if missing:
        return None, missing + [f"Run: python scripts/fetch_local_stt_models.py --dest \"{root}\""]

    return ModelFiles.speaker_only(vad, embedding if diarization else None), []


def _libraries():
    try:
        import numpy
        import sherpa_onnx
    except ImportError:
        raise LocalEngineUnavailable(["The Python packages 'sherpa-onnx' and 'numpy' are not installed. Run: pip install sherpa-onnx numpy"]) from None

    return numpy, sherpa_onnx


# ---- speech finding -------------------------------------------------------------------------------------------------------------------------


class SherpaVad:
    """One per stream. The Silero detector keeps its own state, so a new one is built for every recording."""

    def __init__(self, numpy, sherpa_onnx, model: Path, *, threshold: float = 0.5, min_silence_s: float = 0.5, min_speech_s: float = 0.25,
                 max_speech_s: float = 24.0) -> None:
        self._np = numpy
        config = sherpa_onnx.VadModelConfig(
            silero_vad=sherpa_onnx.SileroVadModelConfig(
                model=str(model), threshold=threshold, min_silence_duration=min_silence_s, min_speech_duration=min_speech_s,
                max_speech_duration=max_speech_s, window_size=WINDOW,
            ),
            sample_rate=SAMPLE_RATE_HZ, num_threads=1,
        )
        self._vad = sherpa_onnx.VoiceActivityDetector(config, buffer_size_in_seconds=60)
        self._carry = numpy.zeros(0, dtype=numpy.float32)           # less than one window of samples, kept for the next piece of audio

    def _drain(self) -> List[Tuple[int, int]]:
        spans: List[Tuple[int, int]] = []

        while not self._vad.empty():
            front = self._vad.front
            start, length = int(front.start), len(front.samples)
            self._vad.pop()
            spans.append((start * 1000 // SAMPLE_RATE_HZ, (start + length) * 1000 // SAMPLE_RATE_HZ))

        return spans

    def accept(self, pcm_s16le: bytes) -> List[Tuple[int, int]]:
        # the detector only works when it is given exactly one window (512 samples) at a time: a larger piece is silently mis-positioned
        samples = self._np.concatenate([self._carry, self._np.frombuffer(pcm_s16le, dtype=self._np.int16).astype(self._np.float32) / 32768.0])
        whole = len(samples) // WINDOW * WINDOW

        for start in range(0, whole, WINDOW):
            self._vad.accept_waveform(samples[start:start + WINDOW])

        self._carry = samples[whole:]

        return self._drain()

    def flush(self) -> List[Tuple[int, int]]:
        if len(self._carry):
            self._vad.accept_waveform(self._np.concatenate([self._carry, self._np.zeros(WINDOW - len(self._carry), dtype=self._np.float32)]))
            self._carry = self._carry[:0]

        self._vad.flush()

        return self._drain()


# ---- recognition ----------------------------------------------------------------------------------------------------------------------------


class SherpaWhisper:
    """Whisper through sherpa-onnx. A recogniser is built for each language the first time it is needed ("" = let Whisper detect the language)."""

    def __init__(self, numpy, sherpa_onnx, files: ModelFiles, *, threads: int = 2) -> None:
        self._np = numpy
        self._sherpa = sherpa_onnx
        self._files = files
        self._threads = threads
        self._recognisers: dict[str, object] = {}

    @property
    def model_name(self) -> str:
        return f"whisper-{self._files.whisper_size} (int8, sherpa-onnx)"

    def _recogniser(self, language: str):
        found = self._recognisers.get(language)

        if found is None:
            found = self._sherpa.OfflineRecognizer.from_whisper(
                encoder=str(self._files.encoder), decoder=str(self._files.decoder), tokens=str(self._files.tokens),
                language=language, task="transcribe", num_threads=self._threads,
            )
            self._recognisers[language] = found

        return found

    def warm_up(self, language: str = "") -> None:
        """Build a recogniser now (so a missing or damaged model is found when the server starts, not during a consultation)."""

        self._recogniser(language)

    def transcribe(self, pcm_s16le: bytes, sample_rate_hz: int, language: Optional[str]) -> Transcription:
        samples = self._np.frombuffer(pcm_s16le, dtype=self._np.int16).astype(self._np.float32) / 32768.0
        recogniser = self._recogniser(language or "")
        stream = recogniser.create_stream()
        stream.accept_waveform(sample_rate_hz, samples)
        recogniser.decode_stream(stream)
        result = stream.result
        text = (getattr(result, "text", "") or "").strip()
        code = (getattr(result, "lang", "") or "").strip()

        return Transcription(text=text, language=code or language)


# ---- speaker grouping -----------------------------------------------------------------------------------------------------------------------


WINDOW_S = 1.5                    # a speaker embedding is taken over this much speech (shorter is noisier)
HOP_S = 0.75
MIN_WINDOW_S = 0.8                # speech shorter than this is not given a voice: it is left without a label
SMOOTH_RADIUS = 1                 # a lone window whose neighbours (in the same stretch) agree with each other takes their label
CUT_SEARCH_S = 0.4                # where voices change inside one stretch, the cut is made at the quietest moment within this much of the estimate


def _embedding_extractor(sherpa_onnx, embedding_path: Path, threads: int):
    """The sherpa-onnx speaker-embedding extractor, built once and reused by both SherpaDiarizer (grouping unknown
    voices) and SherpaVoiceEmbedder (describing one already-known voice) -- the same model, two different jobs."""

    config = sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(embedding_path), num_threads=threads)

    if not config.validate():
        raise LocalEngineUnavailable(["The speaker-embedding model could not be loaded (the file may be damaged)."])

    return sherpa_onnx.SpeakerEmbeddingExtractor(config)


def _embed_with(numpy, extractor, samples) -> object:
    stream = extractor.create_stream()
    stream.accept_waveform(SAMPLE_RATE_HZ, samples)
    stream.input_finished()

    return _unit(numpy, extractor.compute(stream))


def _voiced_only(numpy, vad, samples, pcm_s16le: bytes):
    """Only the spans of ``samples`` (float32, matching ``pcm_s16le``) that ``vad`` calls speech, concatenated in
    order -- leading, trailing and internal silence trimmed out. ``vad`` only needs ``.accept(pcm_s16le) ->
    [(start_ms, end_ms), ...]`` and ``.flush() -> [...]``, so a test can hand this a stub that reports fixed
    spans instead of running the real Silero detector. Kept separate from SherpaVoiceEmbedder.embed so the
    trimming itself has pure-math test coverage, the same way probe_run_for_hidden_voice does."""

    spans = vad.accept(pcm_s16le) + vad.flush()

    if not spans:
        return samples[:0]

    return numpy.concatenate([samples[a * SAMPLE_RATE_HZ // 1000: b * SAMPLE_RATE_HZ // 1000] for a, b in spans])


def _unit(numpy, vector):
    vector = numpy.asarray(vector, dtype=numpy.float64)
    norm = float(numpy.linalg.norm(vector))

    return vector / norm if norm > 0 else vector


def cluster_by_similarity(numpy, vectors: List[object], threshold: float) -> List[int]:
    """Group unit vectors by cosine similarity: each goes to the group whose centre is most similar if that similarity reaches ``threshold``, else it
    starts a new group; then every vector is re-assigned to the nearest centre a few times. Deterministic. No number of groups is assumed.

    The threshold errs towards MORE groups: one person split into two groups costs the doctor one extra choice (both can be the same role), while two
    people merged into one group would put one person's words under the other's role and nothing on the page could tell."""

    if not vectors:
        return []

    labels: List[int] = []
    centres: List[object] = []

    for vector in vectors:
        best, best_similarity = -1, -2.0

        for index, centre in enumerate(centres):
            similarity = float(numpy.dot(vector, _unit(numpy, centre)))

            if similarity > best_similarity:
                best, best_similarity = index, similarity

        if best >= 0 and best_similarity >= threshold:
            labels.append(best)
            centres[best] = numpy.mean([v for v, l in zip(vectors, labels) if l == best], axis=0)
        else:
            labels.append(len(centres))
            centres.append(vector)

    for _ in range(3):
        centres = [numpy.mean([v for v, l in zip(vectors, labels) if l == k], axis=0) if any(l == k for l in labels) else centres[k] for k in range(len(centres))]
        labels = [int(numpy.argmax([float(numpy.dot(v, _unit(numpy, c))) for c in centres])) for v in vectors]

    return labels


# A standard consultation has two people. ``cluster_by_similarity`` is deliberately biased the other way (more
# groups, never fewer, on the theory above), so a quiet or short-but-real aside from a person already in the
# recording can end up as its own extra group instead of joining theirs -- this is the over-fragmentation this
# project's own task notes describe (speaker_0/1/2/5 plus an unlabelled segment on a two-person recording).
#
# ``merge_toward_expected`` is an optional, conservative correction for that: when the caller says how many
# speakers to expect, it repeatedly merges the two most similar remaining groups, but ONLY while the best
# remaining pair is still at least ``EXPECTED_SPEAKERS_MERGE_FLOOR`` similar -- it stops short of the target
# rather than force two groups together on weak evidence. The default floor is lower than the split threshold on
# purpose (merging needs less certainty than splitting does: the risk of the two kinds of mistake is not
# symmetric here), but it is not a guess -- it was set from a reproduced case: a short (1.2 s), quiet, noisy
# aside spliced from a DOCTOR's own voice inside a known two-person recording (see
# tests/fixtures/voice/make_phase1_diarization_fixture.py) was, before this change, split into its own third
# group; after the split, its group's centre was 0.483 cosine-similar to the real doctor group's centre, while
# the two real, different speakers' groups were only 0.270 similar to each other. 0.42 sits between those two
# numbers: comfortably below the same-speaker case that should merge, comfortably above the different-speaker
# case that must not. This is one data point, not a proof, so the floor stays overridable.
EXPECTED_SPEAKERS_MERGE_FLOOR = 0.42

# Evidence-based thresholds for SherpaDiarizer.closest_to_reference (Phase 1, item 3: "persistent doctor voice
# enrollment"), measured on this project's own real fixtures against this same embedding model: real same-speaker
# similarity never fell below ~0.5, and the real margin between the correct speaker and the wrong one was never
# below ~0.62 -- both floors sit well under the weakest real measurement, so a genuine match is never refused,
# while a coincidental, borderline similarity (two different voices that happen to sound a little alike) is.
REFERENCE_MIN_SIMILARITY = 0.5
REFERENCE_MARGIN_FLOOR = 0.25


def merge_toward_expected(numpy, vectors: List[object], groups: List[int], expected_speakers: Optional[int], merge_floor: float) -> List[int]:
    """If ``expected_speakers`` is given and clustering produced more groups than that, merge the two most similar
    remaining groups, repeatedly, stopping as soon as either the target count is reached or the best remaining
    pair is less than ``merge_floor`` similar -- whichever comes first. Never merges two groups the audio itself
    does not support merging, so asking for two speakers never forces a third, genuinely different voice under
    one of the first two: it can still come back with more than two groups if that is what the evidence says."""

    if not groups or expected_speakers is None or expected_speakers < 1:
        return groups

    groups = list(groups)
    distinct = sorted(set(groups))

    while len(distinct) > expected_speakers:
        centres = {g: _unit(numpy, numpy.mean([v for v, l in zip(vectors, groups) if l == g], axis=0)) for g in distinct}
        best_pair, best_similarity = None, -2.0

        for i, a in enumerate(distinct):
            for b in distinct[i + 1:]:
                similarity = float(numpy.dot(centres[a], centres[b]))

                if similarity > best_similarity:
                    best_pair, best_similarity = (a, b), similarity

        if best_pair is None or best_similarity < merge_floor:
            break

        a, b = best_pair
        groups = [a if g == b else g for g in groups]
        distinct = sorted(set(groups))

    return groups


# PHASE 1, item 1 ("speaker-turn and transcript alignment, particularly segments containing both Doctor and
# Patient speech"): reproduced on real audio (not assumed) that a SHORT interjection from the other person --
# e.g. a quick "mm-hmm" or a word talked over, with no real pause around it -- can be completely invisible to the
# main pass above. The main pass embeds WINDOW_S=1.5s windows every HOP_S=0.75s; a continuous run of speech that
# contains, say, 2s of the doctor, 0.6s of the patient, then 2s more of the doctor (all with <250ms of silence
# between them, so the VAD never cuts it into separate spans) still has every one of its embedding windows
# MOSTLY doctor audio, so every window's embedding lands closest to the doctor's own centre: the patient's
# interjection is averaged away rather than detected, and the whole run is confidently reported as one speaker's
# turn with no sign anything else was said. A 3-4s doctor run with a spliced-in 0.6s patient clip and a 0-150ms
# gap on each side came back as a single, unbroken turn every time against this project's own real sherpa-onnx
# engine -- the interjection was not merged into the wrong speaker as a separate, ambiguous turn (which the
# alignment layer in medscribe/adapters/local_stt.py already handles safely); it was never reported as
# happening at all.
#
# probe_run_for_hidden_voice re-embeds one already-labelled run at a finer resolution (short enough that a brief
# interjection can dominate a window of its own) and clusters those embeddings with the SAME similarity threshold
# the main pass already uses -- no new number to calibrate. A run that probes as one voice (the ordinary case)
# is unchanged. A run that probes as more than one voice gets its minority stretch(es) carved out as their own,
# separate, freshly-labelled turns, which is enough for the EXISTING alignment logic in local_stt.py (speaker_for
# / pieces_at_voice_changes, unchanged by this fix) to recognise the stretch as shared between two voices, split
# it at the right place, and send each piece to the recogniser on its own -- exactly the behaviour "a segment
# that two voices share... gets NO [single, wrong] label" already promises, now actually reached for this case.
PROBE_WINDOW_S = 0.6                 # short enough for a brief interjection to dominate a window of its own
PROBE_HOP_S = 0.3
PROBE_MIN_RUN_S = 2.0                # a run shorter than this is already close to one main window; probing it adds noise, not signal
PROBE_MIN_HOLD_S = 0.45              # a probe disagreement shorter than this is one noisy window, not a turn -- left in its run

# A short (PROBE_WINDOW_S) window is noisier than the main pass's own (WINDOW_S) one, so it is compared against
# the run's OWN centre (the mean of the real, longer main-pass windows already agreed to be this run -- not
# against a fresh clustering of the noisy short windows themselves) rather than reusing the main similarity
# threshold, which was calibrated for the main pass's longer, steadier windows and is too strict here: tried
# first and measured directly against this project's own six two-person fixtures, every genuinely single-speaker
# utterance over 2s picked up several spurious probe splits (labels_used jumped from 2 to 3-6 on every one of
# them). Measuring real same-speaker vs. real different-speaker probe-window-to-run-centre similarity on those
# same six fixtures instead: a probe window of the SAME speaker the run belongs to is >=0.51 similar to the
# run's centre 95% of the time (mean 0.68, one outlier as low as 0.266); a probe window from the recording's
# OTHER, genuinely different speaker is <=0.45 similar 95% of the time (mean 0.16). PROBE_SPLIT_FLOOR sits just
# above that second number, so nearly every window of a real second voice is caught while only the rare noisy
# dip from the SAME speaker is, and even that is protected by PROBE_MIN_HOLD_S: a lone low window does not
# count, only a held run of them does -- the same kind of smoothing the main pass already applies to a lone
# disagreeing window.
PROBE_SPLIT_FLOOR = 0.46


def probe_run_for_hidden_voice(numpy, embed, samples, start_ms: int, end_ms: int, centre) -> List[Tuple[int, int]]:
    """Finer-grained second look at one already-labelled run (see the comment above), compared against the run's
    OWN centre embedding (not a fresh clustering of the noisy short windows themselves). Returns the (start_ms,
    end_ms) sub-stretches where the run's own voice is NOT a good match for at least ``PROBE_MIN_HOLD_S``
    straight, each one a short voice the main pass's wider windows averaged away. Empty when the run probes as a
    single voice throughout, which is true for almost every run almost all the time."""

    if end_ms - start_ms < int(PROBE_MIN_RUN_S * 1000):
        return []

    window, hop = int(PROBE_WINDOW_S * 1000), int(PROBE_HOP_S * 1000)
    edges: List[Tuple[int, int]] = []
    position = start_ms

    while position + window < end_ms:
        edges.append((position, position + window))
        position += hop

    edges.append((end_ms - window, end_ms))

    if len(edges) < 2:
        return []

    similarities = [float(numpy.dot(embed(samples[a * SAMPLE_RATE_HZ // 1000: b * SAMPLE_RATE_HZ // 1000]), centre)) for a, b in edges]
    hidden: List[Tuple[int, int]] = []
    held: List[Tuple[int, int]] = []        # the consecutive low-similarity windows seen so far, not yet long enough to count

    for (a, b), similarity in zip(edges, similarities):
        if similarity < PROBE_SPLIT_FLOOR:
            held.append((a, b))
        elif held:
            # a single low window overlaps its neighbours enough that its own width alone could pass
            # PROBE_MIN_HOLD_S -- that is one noisy window, not a held voice, so at least two in a row are
            # required (the same kind of smoothing the main pass already applies to a lone disagreeing window)
            if len(held) >= 2 and held[-1][1] - held[0][0] >= int(PROBE_MIN_HOLD_S * 1000):
                hidden.append((held[0][0], held[-1][1]))
            held = []

    if len(held) >= 2 and held[-1][1] - held[0][0] >= int(PROBE_MIN_HOLD_S * 1000):
        hidden.append((held[0][0], held[-1][1]))

    return hidden


# What to do with a stretch probe_run_for_hidden_voice flagged (regression fix after Phase 1, item 4). The probe compares short
# windows with the run's OWN centre only, so on audio that is less clean than the synthetic fixtures (a real microphone, room echo,
# a recording played through a speaker) it also flags pieces of the run's OWN voice, and each one used to become a brand-new
# label: the same two people came back as 5-11 labels (measured: the six fixtures through a simulated room path, A/B against
# every earlier version; and a real two-voice recording on the project owner's machine, where all five extra labels were pieces
# whose voice was clearly closest to their own run's voice -- 0.54 vs 0.16, 0.58 vs 0.27, 0.69 vs 0.29, 0.39 vs 0.33, 0.50 vs 0.25).
# So the flagged stretch is now compared, as a whole, with EVERY voice the main pass found:
#   * closest to the run's own voice            -> not a different voice: no cut, the run stays as the main pass reported it;
#   * clearly closest to another voice found    -> that voice's label (the interjection item 1 is about, now under the right label);
#   * no other voice found, or too close to call -> a fresh label of its own, exactly as before: genuinely uncertain, never guessed.
HIDDEN_KEEP = "keep"
HIDDEN_FRESH = "fresh"
HIDDEN_REASSIGN_MARGIN = 0.05        # "clearly closest to another voice": ahead of the run's own voice by at least this much


def place_hidden_stretch(numpy, vector, own_group: int, centres: dict, margin: float = HIDDEN_REASSIGN_MARGIN):
    """HIDDEN_KEEP, HIDDEN_FRESH, or the group number of the other main-pass voice the flagged stretch belongs to. ``vector`` is the
    stretch's own (unit) embedding, ``centres`` the main pass's group centres (unit vectors) by group number."""

    if own_group not in centres:
        return HIDDEN_FRESH

    own = float(numpy.dot(vector, centres[own_group]))
    others = {g: float(numpy.dot(vector, c)) for g, c in centres.items() if g != own_group}

    if not others:
        return HIDDEN_FRESH

    best = max(others, key=others.get)

    if others[best] <= own:
        return HIDDEN_KEEP

    if others[best] - own >= margin:
        return best

    return HIDDEN_FRESH


class SherpaDiarizer:
    """Speaker grouping from the audio alone: find the speech, take a speaker embedding over short windows of it, group the windows by similarity.

    It does not know how many people there are and it does not know who anybody is. Where the voice changes inside one stretch of speech it cuts at
    the quietest moment near the change. Speech too short to describe a voice is left without a label. It reports no score, because the models
    produce none that means anything on its own."""

    def __init__(self, numpy, sherpa_onnx, files: ModelFiles, *, threshold: float = 0.6, threads: int = 2, min_silence_s: float = 0.25,
                 expected_speakers: Optional[int] = None, merge_floor: float = EXPECTED_SPEAKERS_MERGE_FLOOR) -> None:
        assert files.embedding is not None
        self._np = numpy
        self._sherpa = sherpa_onnx
        self._files = files
        self._threshold = threshold
        self._min_silence = min_silence_s
        # Optional, conservative correction for over-fragmentation (see merge_toward_expected above). None (the
        # default) leaves every existing recording's behaviour exactly as it was.
        self._expected_speakers = expected_speakers
        self._merge_floor = merge_floor
        self._extractor = _embedding_extractor(sherpa_onnx, files.embedding, threads)
        self._info = DiarizationInfo(name="speaker-embedding grouping (sherpa-onnx)", model=files.embedding.stem, deployment="local")

    @property
    def info(self) -> DiarizationInfo:
        return self._info

    def _speech(self, pcm_s16le: bytes) -> List[Tuple[int, int]]:
        vad = SherpaVad(self._np, self._sherpa, self._files.vad, min_silence_s=self._min_silence, min_speech_s=0.2)
        spans = vad.accept(pcm_s16le)

        return spans + vad.flush()

    def _embed(self, samples) -> object:
        return _embed_with(self._np, self._extractor, samples)

    def _windows(self, spans: List[Tuple[int, int]]) -> List[Tuple[int, int, int]]:
        """(start_ms, end_ms, span index) for each window to embed."""

        out: List[Tuple[int, int, int]] = []
        window, hop, minimum = int(WINDOW_S * 1000), int(HOP_S * 1000), int(MIN_WINDOW_S * 1000)

        for index, (start, end) in enumerate(spans):
            if end - start < minimum:
                continue

            if end - start <= window + hop // 2:
                out.append((start, end, index))
                continue

            position = start

            while position + window < end:
                out.append((position, position + window, index))
                position += hop

            out.append((end - window, end, index))

        return out

    def _quietest(self, samples, estimate_ms: int, lo_ms: int, hi_ms: int) -> int:
        """The moment near ``estimate_ms`` (within the search distance, inside [lo_ms, hi_ms]) where the audio is quietest, in 20 ms steps."""

        a, b = max(lo_ms, estimate_ms - int(CUT_SEARCH_S * 1000)), min(hi_ms, estimate_ms + int(CUT_SEARCH_S * 1000))
        step = SAMPLE_RATE_HZ // 50
        best, best_energy = estimate_ms, None

        for start in range(a * SAMPLE_RATE_HZ // 1000, max(b * SAMPLE_RATE_HZ // 1000 - step, a * SAMPLE_RATE_HZ // 1000 + 1), step):
            frame = samples[start:start + step]

            if len(frame) < step:
                break

            energy = float(self._np.mean(frame.astype(self._np.float64) ** 2))

            if best_energy is None or energy < best_energy:
                best, best_energy = start * 1000 // SAMPLE_RATE_HZ, energy

        return best

    def diarize(self, pcm_s16le: bytes, sample_rate_hz: int) -> Sequence[SpeakerTurn]:
        if sample_rate_hz != SAMPLE_RATE_HZ:
            raise DiarizationFailure("unsupported_sample_rate")

        try:
            samples = self._np.frombuffer(pcm_s16le, dtype=self._np.int16).astype(self._np.float32) / 32768.0
            spans = self._speech(pcm_s16le)
            windows = self._windows(spans)

            if not windows:
                return []

            vectors = [self._embed(samples[a * SAMPLE_RATE_HZ // 1000:b * SAMPLE_RATE_HZ // 1000]) for a, b, _ in windows]
            groups = cluster_by_similarity(self._np, vectors, self._threshold)
            groups = merge_toward_expected(self._np, vectors, groups, self._expected_speakers, self._merge_floor)
        except DiarizationFailure:
            raise
        except Exception:  # noqa: BLE001 - the library's message is never passed on
            raise DiarizationFailure("diarization_failed") from None

        # one stretch of speech at a time: its windows, their groups, and the places where the group changes
        by_span: dict[int, List[int]] = {}

        for position, (_a, _b, span) in enumerate(windows):
            by_span.setdefault(span, []).append(position)

        first_seen: dict[int, str] = {}
        runs: List[List[object]] = []                  # [start_ms, end_ms, group, span index]

        for span, positions in by_span.items():
            labels = [groups[p] for p in positions]

            # a lone window that disagrees with both neighbours is noise, not a speaker
            for i in range(1, len(labels) - 1):
                if labels[i - 1] == labels[i + 1] != labels[i]:
                    labels[i] = labels[i - 1]

            # at the edge of a stretch a single window is too little to claim a change of voice: it takes its neighbour's group
            if len(labels) >= 3:
                if labels[0] != labels[1] and labels[1] == labels[2]:
                    labels[0] = labels[1]

                if labels[-1] != labels[-2] and labels[-2] == labels[-3]:
                    labels[-1] = labels[-2]

            # two windows that disagree: the audio does not settle who spoke, so nobody is named for this stretch
            if len(labels) == 2 and labels[0] != labels[1]:
                continue

            for position, group in zip(positions, labels):
                start, end, _ = windows[position]

                if runs and runs[-1][3] == span and runs[-1][2] == group:
                    runs[-1][1] = end
                elif runs and runs[-1][3] == span:
                    cut = self._quietest(samples, (int(runs[-1][1]) + start) // 2, int(runs[-1][0]), end)      # the windows overlap: the change is between them
                    runs[-1][1] = cut
                    runs.append([cut, end, group, span])
                else:
                    runs.append([start, end, group, span])

        # a second, finer look at each run for a short interjection the main pass's wider windows averaged away
        # (see probe_run_for_hidden_voice above). Each hidden stretch found is then placed by place_hidden_stretch:
        # left in its run when it sounds most like the run's own voice, given the other voice's label when it clearly
        # sounds like that voice, otherwise its own fresh group number -- a separate, genuinely uncertain voice.
        next_group = (max(groups) + 1) if groups else 0
        refined: List[List[object]] = []
        centres = {g: _unit(self._np, self._np.mean([v for v, owner in zip(vectors, groups) if owner == g], axis=0)) for g in set(groups)}

        for start, end, group, span in runs:
            contributing = [vectors[p] for p in range(len(windows))
                            if windows[p][2] == span and groups[p] == group and windows[p][0] < end and windows[p][1] > start]

            if not contributing:
                refined.append([start, end, group, span])
                continue

            centre = _unit(self._np, self._np.mean(contributing, axis=0))
            hidden = sorted((a, b) for a, b in probe_run_for_hidden_voice(self._np, self._embed, samples, int(start), int(end), centre) if b > a)
            cursor = start

            for a, b in hidden:
                a, b = max(a, cursor), min(b, end)

                if a >= b:
                    continue

                placed = place_hidden_stretch(self._np, self._embed(samples[a * SAMPLE_RATE_HZ // 1000:b * SAMPLE_RATE_HZ // 1000]), group, centres)

                if placed == HIDDEN_KEEP:
                    continue                                        # the run's own voice after all: no cut

                if a > cursor:
                    refined.append([cursor, a, group, span])

                if placed == HIDDEN_FRESH:
                    refined.append([a, b, next_group, span])
                    next_group += 1
                else:
                    refined.append([a, b, placed, span])

                cursor = b

            if cursor < end:
                refined.append([cursor, end, group, span])

        runs = sorted(refined, key=lambda run: (run[0], run[1]))

        turns: List[SpeakerTurn] = []

        for start, end, group, _span in runs:
            label = first_seen.setdefault(int(group), f"speaker_{len(first_seen)}")        # numbered in order of first appearance
            turns.append(SpeakerTurn(start_ms=int(start), end_ms=int(end), label=label))

        return turns

    def voice_similarities(
        self, pcm_s16le: bytes, sample_rate_hz: int, turns: Sequence[SpeakerTurn], spans: Sequence[Tuple[int, int]],
        *, min_turn_ms: int = 1000, window_ms: int = int(WINDOW_S * 1000),
    ) -> List[Dict[str, float]]:
        """Phase 1, item 4, fix 5: for each ``(start_ms, end_ms)`` of ``spans``, how close the audio around it sounds to each label's voice,
        as a cosine similarity. A label's voice is the centre of its turns of at least ``min_turn_ms`` (made as closest_to_reference makes
        it); the audio compared is ``window_ms`` centred on the span (the span itself when longer) -- the window length the main pass
        compares. READ ONLY: nothing about the turns or diarize() changes. ``{}`` for a span that could not be compared; never raises."""

        empty: List[Dict[str, float]] = [{} for _ in spans]

        if sample_rate_hz != SAMPLE_RATE_HZ:
            return empty

        try:
            samples = self._np.frombuffer(pcm_s16le, dtype=self._np.int16).astype(self._np.float32) / 32768.0
            total_ms = len(samples) * 1000 // SAMPLE_RATE_HZ
            centres: Dict[str, object] = {}

            for label in sorted({t.label for t in turns}):
                pieces = [self._embed(samples[t.start_ms * SAMPLE_RATE_HZ // 1000:t.end_ms * SAMPLE_RATE_HZ // 1000])
                          for t in turns if t.label == label and t.end_ms - t.start_ms >= min_turn_ms]

                if pieces:
                    centres[label] = _unit(self._np, self._np.mean(pieces, axis=0))

            out: List[Dict[str, float]] = []

            for start, end in spans:
                half, middle = max(window_ms, end - start) // 2, (start + end) // 2
                lo, hi = max(0, middle - half), min(total_ms, middle + half)

                if hi - lo < 400 or not centres:
                    out.append({})
                    continue

                vector = _unit(self._np, self._embed(samples[lo * SAMPLE_RATE_HZ // 1000:hi * SAMPLE_RATE_HZ // 1000]))
                out.append({label: float(self._np.dot(vector, centre)) for label, centre in centres.items()})

            return out
        except Exception:  # noqa: BLE001 - a failed comparison only means nothing is decided from it
            return empty

    def segment_voice_evidence(
        self, pcm_s16le: bytes, sample_rate_hz: int, turns: Sequence[SpeakerTurn], spans: Sequence[Tuple[int, int]], *,
        voices: Sequence[str], doctor_label: Optional[str], reference: Optional[Sequence[float]],
    ) -> List[SegmentVoiceEvidence]:
        """Automatic speaker resolution: the acoustic evidence of each segment (``segment_voice_evidence`` above), with this diarizer's own embedding
        model. READ ONLY: nothing about the turns, the segments or diarize() changes. ``[]`` when it cannot be measured; never raises."""

        if sample_rate_hz != SAMPLE_RATE_HZ:
            return []

        try:
            samples = self._np.frombuffer(pcm_s16le, dtype=self._np.int16).astype(self._np.float32) / 32768.0

            return segment_voice_evidence(self._np, self._embed, samples, turns, spans, voices=voices, doctor_label=doctor_label, reference=reference)
        except Exception:  # noqa: BLE001 - a failed measurement only means no automatic evidence: the transcript is unchanged
            return []

    def closest_to_reference(
        self, pcm_s16le: bytes, sample_rate_hz: int, turns: Sequence[SpeakerTurn], reference_embedding: Sequence[float],
        *, min_similarity: float = REFERENCE_MIN_SIMILARITY, margin_floor: float = REFERENCE_MARGIN_FLOOR, min_turn_ms: int = 400,
    ) -> Tuple[Optional[str], float, float]:
        """Phase 1, item 3 ("persistent doctor voice enrollment"): is one of THESE turns the enrolled doctor?

        ``(label, best_similarity, margin)``. ``label`` is ``None`` -- never guessed -- unless the best-matching
        label clears BOTH ``min_similarity`` (close enough to the reference on its own) and ``margin_floor`` (far
        enough ahead of the next-best label that the choice is not a coin toss between two similar voices). Both
        floors are evidence-based: measured on this project's own real fixtures against this same embedding model
        (see the Phase 1, item 3 evaluation this project ran) -- not guessed constants.

        Reuses the SAME embedding extractor ``diarize()`` itself uses (an apples-to-apples comparison against
        whatever model actually produced ``reference_embedding`` is the CALLER's job -- see
        ``medscribe/ports/voice_embedding.py``'s model_name rule; this method does not check it). It does NOT reuse
        ``diarize()``'s own internal window embeddings (those are discarded once clustering finishes) -- it
        recomputes one centroid per distinct label directly from ``turns``, which is cheap next to the diarization
        pass that already produced them, and keeps this entirely additive: nothing about ``diarize()`` itself is
        touched by a reference being available or not.
        """

        try:
            samples = self._np.frombuffer(pcm_s16le, dtype=self._np.int16).astype(self._np.float32) / 32768.0
            reference = _unit(self._np, self._np.asarray(reference_embedding, dtype=self._np.float64))
            labels = sorted({t.label for t in turns})
            scores: dict[str, float] = {}

            for label in labels:
                pieces = [
                    self._embed(samples[t.start_ms * SAMPLE_RATE_HZ // 1000: t.end_ms * SAMPLE_RATE_HZ // 1000])
                    for t in turns if t.label == label and t.end_ms - t.start_ms >= min_turn_ms
                ]

                if not pieces:
                    continue

                centroid = _unit(self._np, self._np.mean(pieces, axis=0))
                scores[label] = float(self._np.dot(centroid, reference))
        except Exception:  # noqa: BLE001 - the library's message is never passed on; a failed comparison is simply "no match", never a crash
            return None, 0.0, 0.0

        if not scores:
            return None, 0.0, 0.0

        ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
        best_label, best_similarity = ranked[0]
        runner_up = ranked[1][1] if len(ranked) > 1 else -1.0
        margin = best_similarity - runner_up

        if best_similarity >= min_similarity and margin >= margin_floor:
            return best_label, best_similarity, margin

        return None, best_similarity, margin


# --- Automatic speaker resolution: acoustic evidence for each segment (read only: nothing about the turns or the segments changes) ----------------
# Measured on this project's synthetic fixtures with this embedding model (two voices, leave-one-out profiles, each utterance and its first 0.4 / 0.6
# / 0.8 / 1.0 / 1.5 s): a segment's OWN audio is compared, never a window that reaches into its neighbours (a short reply between two turns of the
# other voice would otherwise sound like them). Below EVIDENCE_MIN_MS nothing is measured.
EVIDENCE_MIN_MS = 300
DOCTOR_PROFILE_MIN_MS = 1_500          # the doctor's voice in this consultation: the turns of the reference-matched label at least this long ...
DOCTOR_PROFILE_MIN_REFERENCE = 0.3     # ... that sound at least this much like the enrolled voice
PATIENT_PROFILE_MIN_MS = 2_000         # the temporary patient profile: the other voice's turns at least this long ...
PATIENT_PROFILE_MAX_DOCTOR = 0.5       # ... that do not sound like the doctor (below the doctor-reference floor REFERENCE_MIN_SIMILARITY)


def segment_voice_evidence(numpy, embed: Callable[[object], object], samples, turns: Sequence[SpeakerTurn], spans: Sequence[Tuple[int, int]], *,
                           voices: Sequence[str], doctor_label: Optional[str], reference: Optional[Sequence[float]]) -> List[SegmentVoiceEvidence]:
    """For each ``(start_ms, end_ms)`` of ``spans``: how its own audio sounds against the doctor's voice in this consultation, a temporary patient
    profile and the enrolled reference (see ``SegmentVoiceEvidence``). ``voices`` are the labels of the recording's real voices (at least a few
    seconds each); ``doctor_label`` the one the enrolled reference identified (None: no doctor profile, so no patient profile either -- the other
    voice is only "the patient" because the doctor is known). With three or more voices no patient profile is made (the patient cannot be told from
    a companion by sound alone). ``embed`` maps float samples to a unit vector. Pure apart from ``embed``.

    Leave one out: a segment is never compared with a profile that contains its own audio (the turns overlapping it are left out of both profiles
    for that comparison), so a mislabelled turn cannot vouch for itself. A turn joins the doctor's profile only when it sounds at least a little like
    the enrolled reference (``DOCTOR_PROFILE_MIN_REFERENCE``), and the patient's only when it does NOT sound like the reference (below the reference
    floor), so one mislabelled turn cannot pull either profile toward the wrong voice."""

    def clip(a: int, b: int):
        return samples[a * SAMPLE_RATE_HZ // 1000:b * SAMPLE_RATE_HZ // 1000]

    ref = _unit(numpy, numpy.asarray(reference, dtype=numpy.float64)) if reference is not None else None
    doctor_turns: List[Tuple[int, int, object]] = []
    patient_turns: List[Tuple[int, int, object]] = []
    patient_label = None

    if doctor_label is not None:
        for t in turns:
            if t.label == doctor_label and t.end_ms - t.start_ms >= DOCTOR_PROFILE_MIN_MS:
                vector = embed(clip(t.start_ms, t.end_ms))

                if ref is None or float(numpy.dot(vector, ref)) >= DOCTOR_PROFILE_MIN_REFERENCE:
                    doctor_turns.append((t.start_ms, t.end_ms, vector))

        others = [v for v in voices if v != doctor_label]

        if doctor_turns and len(others) == 1:
            whole_doctor = _unit(numpy, numpy.mean([v for _a, _b, v in doctor_turns], axis=0))

            for t in turns:
                if t.label == others[0] and t.end_ms - t.start_ms >= PATIENT_PROFILE_MIN_MS:
                    vector = embed(clip(t.start_ms, t.end_ms))
                    anchor = ref if ref is not None else whole_doctor

                    if float(numpy.dot(vector, anchor)) < PATIENT_PROFILE_MAX_DOCTOR:
                        patient_turns.append((t.start_ms, t.end_ms, vector))

            patient_label = others[0] if patient_turns else None

    audio_ms = len(samples) * 1000 // SAMPLE_RATE_HZ

    def profile(members: List[Tuple[int, int, object]], a: int, b: int):
        kept = [v for start, end, v in members if end <= a or start >= b]          # never the segment's own audio

        return _unit(numpy, numpy.mean(kept, axis=0)) if kept else None

    out: List[SegmentVoiceEvidence] = []

    for a, b in spans:
        length = max(b - a, 1)
        shares: Dict[str, int] = {}

        for t in turns:
            covered = min(b, t.end_ms) - max(a, t.start_ms)

            if covered > 0:
                shares[t.label] = shares.get(t.label, 0) + covered

        overlap = tuple(sorted(((label, round(ms / length, 3)) for label, ms in shares.items()), key=lambda item: (-item[1], item[0])))
        measured = b - a if b - a >= EVIDENCE_MIN_MS else 0
        vector = embed(clip(a, b)) if measured else None
        doctor, patient = profile(doctor_turns, a, b), profile(patient_turns, a, b)

        def sim(other, of=None) -> Optional[float]:
            used = vector if of is None else of
            return None if used is None or other is None else round(float(numpy.dot(used, other)), 3)

        head = tail = None
        end = min(b, audio_ms)                                                     # never a window past the end of the audio
        window = min(EDGE_MS, (end - a) // 2)

        if measured and end - a >= EDGE_MIN_SEGMENT_MS and doctor is not None and patient is not None:
            try:
                first, last = embed(clip(a, a + window)), embed(clip(end - window, end))
                head, tail = (sim(doctor, first), sim(patient, first)), (sim(doctor, last), sim(patient, last))
            except Exception:  # noqa: BLE001 - an edge that cannot be measured is left unmeasured; the rest of the evidence stands
                head = tail = None

        out.append(SegmentVoiceEvidence(start_ms=a, end_ms=b, measured_ms=measured, doctor=sim(doctor), patient=sim(patient), reference=sim(ref),
                                        overlap=overlap, doctor_label=doctor_label if doctor_turns else None, patient_label=patient_label,
                                        head=head, tail=tail))

    return out


MIN_REFERENCE_SPEECH_S = 1.0    # a doctor-enrollment clip needs at least this much actual detected speech, after silence is trimmed

# Enrollment quality (Phase 1, item 4: "reject enrollment recordings containing multiple speakers or insufficient clean speech").
# SherpaVoiceEmbedder.screen applies these BEFORE anything is embedded or stored. Evidence (scratch measurement on this project's own
# synthetic fixtures, nemo_en_titanet_small, 1.5 s windows / 0.75 s hop over the voiced speech, split into two groups by average linkage):
# the two groups of a ONE-voice recording were never less alike than 0.653 (12 clips, every doctor and every patient voice, including
# the same base voice at two speeds); those of a TWO-voice recording were never more alike than 0.510 (18 clips, including a doctor's
# whole part with only 2 s of the patient added). The floor sits between them. A second voice shorter than one window (about 1.5 s)
# can hide inside a window and is NOT reliably detected -- a documented limit, not a guarantee.
ENROLLMENT_MIN_SPEECH_S = 5.0          # clear speech needed for a reference, once silence is trimmed (the page asks for about 15 s of reading)
ENROLLMENT_ONE_VOICE_FLOOR = 0.58      # below this, the recording holds more than one voice
ENROLLMENT_CLIP_LEVEL = 32700          # a sample at or above this magnitude (of 32767) counts as clipped
ENROLLMENT_MAX_CLIPPED_FRACTION = 0.005  # more than 0.5 % clipped samples: the recording is distorted, record again at a lower level


def one_voice_similarity(numpy, vectors: Sequence[object]) -> float:
    """How alike the two most different groups of ``vectors`` (unit speaker embeddings of successive stretches of speech) are:
    the vectors are merged by average linkage until two groups are left, and the cosine similarity of the two groups' centres
    is returned. 1.0 when there are fewer than two vectors (nothing to compare). Pure numpy, no model."""

    units = [_unit(numpy, v) for v in vectors]

    if len(units) < 2:
        return 1.0

    groups: List[List[int]] = [[i] for i in range(len(units))]
    pair = [[float(numpy.dot(a, b)) for b in units] for a in units]

    def linkage(a: List[int], b: List[int]) -> float:
        return sum(pair[i][j] for i in a for j in b) / (len(a) * len(b))

    while len(groups) > 2:
        best, best_i, best_j = None, 0, 1

        for i in range(len(groups)):
            for j in range(i + 1, len(groups)):
                value = linkage(groups[i], groups[j])

                if best is None or value > best:
                    best, best_i, best_j = value, i, j

        groups[best_i] = groups[best_i] + groups.pop(best_j)

    first = _unit(numpy, numpy.mean([units[i] for i in groups[0]], axis=0))
    second = _unit(numpy, numpy.mean([units[i] for i in groups[1]], axis=0))

    return float(numpy.dot(first, second))


class SherpaVoiceEmbedder:
    """Describes ONE clip of ONE already-known voice (e.g. a doctor reading a short enrollment phrase, alone) as a
    short embedding vector. See medscribe/ports/voice_embedding.py for the contract this keeps.

    Deliberately simpler than SherpaDiarizer: there is no clustering and no assumption to make about how many
    people are in the clip, because enrollment asks the doctor to record ALONE. This does NOT detect a second
    voice leaking into the clip -- a clip with more than one voice in it produces a blended, less reliable
    embedding rather than a refusal. What it DOES refuse is a clip with no real speech in it at all (silence,
    noise, too short): a run of the same Silero voice-activity detector diarization already uses must find at
    least MIN_REFERENCE_SPEECH_S of speech, trimmed of leading/trailing/internal silence, before an embedding is
    computed -- so a doctor who pauses before speaking does not get that pause baked into their reference."""

    def __init__(self, numpy, sherpa_onnx, vad: Path, embedding: Path, *, threads: int = 2) -> None:
        self._np = numpy
        self._sherpa = sherpa_onnx
        self._vad_file = vad
        self._extractor = _embedding_extractor(sherpa_onnx, embedding, threads)
        self._model_name = embedding.stem

    @property
    def model_name(self) -> str:
        return self._model_name

    def embed(self, pcm_s16le: bytes, sample_rate_hz: int) -> Tuple[float, ...]:
        from medscribe.ports.voice_embedding import VoiceEmbeddingFailure

        if sample_rate_hz != SAMPLE_RATE_HZ:
            raise VoiceEmbeddingFailure("unsupported_sample_rate")

        try:
            samples = self._np.frombuffer(pcm_s16le, dtype=self._np.int16).astype(self._np.float32) / 32768.0
            vad = SherpaVad(self._np, self._sherpa, self._vad_file, min_silence_s=0.25, min_speech_s=0.2)
            voiced = _voiced_only(self._np, vad, samples, pcm_s16le)

            if len(voiced) < int(MIN_REFERENCE_SPEECH_S * SAMPLE_RATE_HZ):
                raise VoiceEmbeddingFailure("clip_too_short_or_silent")

            vector = _embed_with(self._np, self._extractor, voiced)
        except VoiceEmbeddingFailure:
            raise
        except Exception:  # noqa: BLE001 - the library's message is never passed on
            raise VoiceEmbeddingFailure("embedding_failed") from None

        return tuple(float(x) for x in vector)

    def screen(self, pcm_s16le: bytes, sample_rate_hz: int):
        """The enrollment-quality check (``medscribe.ports.voice_embedding.EnrollmentScreeningPort``): one person, speaking clearly,
        for long enough. Raises ``VoiceEmbeddingFailure`` (``clipped_audio``, ``not_enough_speech``, ``multiple_voices``) and
        returns what it measured otherwise. Nothing is kept; the library's own messages are never passed on."""

        from medscribe.ports.voice_embedding import CLIPPED_AUDIO, MULTIPLE_VOICES, NOT_ENOUGH_SPEECH, EnrollmentScreen, VoiceEmbeddingFailure

        if sample_rate_hz != SAMPLE_RATE_HZ:
            raise VoiceEmbeddingFailure("unsupported_sample_rate")

        try:
            raw = self._np.frombuffer(pcm_s16le, dtype=self._np.int16)

            if raw.size and float(self._np.mean(self._np.abs(raw.astype(self._np.int32)) >= ENROLLMENT_CLIP_LEVEL)) > ENROLLMENT_MAX_CLIPPED_FRACTION:
                raise VoiceEmbeddingFailure(CLIPPED_AUDIO)

            samples = raw.astype(self._np.float32) / 32768.0
            vad = SherpaVad(self._np, self._sherpa, self._vad_file, min_silence_s=0.25, min_speech_s=0.2)
            voiced = _voiced_only(self._np, vad, samples, pcm_s16le)
            speech_seconds = len(voiced) / SAMPLE_RATE_HZ

            if speech_seconds < ENROLLMENT_MIN_SPEECH_S:
                raise VoiceEmbeddingFailure(NOT_ENOUGH_SPEECH)

            window, hop = int(WINDOW_S * SAMPLE_RATE_HZ), int(HOP_S * SAMPLE_RATE_HZ)
            vectors = [_embed_with(self._np, self._extractor, voiced[start:start + window]) for start in range(0, len(voiced) - window + 1, hop)]
            similarity = one_voice_similarity(self._np, vectors)
        except VoiceEmbeddingFailure:
            raise
        except Exception:  # noqa: BLE001 - the library's message is never passed on
            raise VoiceEmbeddingFailure("embedding_failed") from None

        if similarity < ENROLLMENT_ONE_VOICE_FLOOR:
            raise VoiceEmbeddingFailure(MULTIPLE_VOICES)

        return EnrollmentScreen(speech_seconds=round(speech_seconds, 2), windows=len(vectors), one_voice_similarity=round(similarity, 3))


def build_voice_embedder(model_dir: Path, *, threads: int = 2) -> "SherpaVoiceEmbedder":
    """The standalone voice embedder (for doctor enrollment), or ``LocalEngineUnavailable`` naming what is missing.
    Reuses the SAME voice-activity and speaker-embedding model files diarization needs (fetched together by
    scripts/fetch_local_stt_models.py), so nothing new has to be downloaded for this feature on a computer that
    already has diarization working."""

    files, missing = locate_speaker_tools(model_dir, diarization=True)

    if files is None:
        raise LocalEngineUnavailable(missing)

    numpy, sherpa_onnx = _libraries()

    try:
        return SherpaVoiceEmbedder(numpy, sherpa_onnx, files.vad, files.embedding, threads=threads)
    except LocalEngineUnavailable:
        raise
    except Exception:  # noqa: BLE001
        raise LocalEngineUnavailable(["The speaker-embedding model could not be loaded (the files may be damaged or for another version). Fetch them again."]) from None


def default_threshold(files: ModelFiles) -> float:
    """The similarity two windows need to be called the same voice, per embedding model (chosen on synthetic voices by scripts/evaluate_local_stt.py)."""

    return THRESHOLDS.get(files.embedding.name if files.embedding else "", 0.6)


# ---- assembly -------------------------------------------------------------------------------------------------------------------------------


@dataclass
class LocalSettings:
    model_dir: Path
    whisper_size: str = "small"
    diarization: bool = True
    threads: int = 2
    diarization_threshold: Optional[float] = None
    # How many speakers to expect, e.g. 2 for a standard doctor/patient consultation. None (the default) leaves
    # today's behaviour exactly as it is: clustering can report any number of groups, never merged. Set it only
    # where that count is actually known; it never forces a merge the audio does not support (see
    # merge_toward_expected above) -- it only lets the diarizer undo a weak, unnecessary split.
    diarization_expected_speakers: Optional[int] = None
    warm_up: bool = True
    notes: List[str] = field(default_factory=list)


@dataclass(frozen=True)
class SpeakerTools:
    """What the Hamsa workflow needs from this computer: where the speech is (so each stretch can be sent for recognition on its own) and, optionally, which
    voice is which. Neither recognises a word."""

    segmenter_factory: Callable[[], SpeechSegmenter]
    diarizer: Optional["SherpaDiarizer"]


def build_speaker_tools(model_dir: Path, *, diarization: bool = True, threads: int = 2, max_speech_s: float = 14.0, threshold: Optional[float] = None,
                         expected_speakers: Optional[int] = None) -> SpeakerTools:
    """The voice-activity detector and the speaker diarizer, or ``LocalEngineUnavailable`` naming what is missing. ``max_speech_s`` keeps every stretch short enough
    for one recognition request. ``expected_speakers`` is optional (see ``merge_toward_expected``); omit it to leave today's behaviour unchanged."""

    files, missing = locate_speaker_tools(model_dir, diarization=diarization)

    if files is None:
        raise LocalEngineUnavailable(missing)

    numpy, sherpa_onnx = _libraries()

    try:
        diarizer = SherpaDiarizer(
            numpy, sherpa_onnx, files, threshold=threshold or default_threshold(files), threads=threads, expected_speakers=expected_speakers,
        ) if diarization else None
    except LocalEngineUnavailable:
        raise
    except Exception:  # noqa: BLE001
        raise LocalEngineUnavailable(["A local speaker model could not be loaded (the files may be damaged or for another version). Fetch them again."]) from None

    return SpeakerTools(lambda: SherpaVad(numpy, sherpa_onnx, files.vad, max_speech_s=max_speech_s), diarizer)


def build_local_stt(settings: LocalSettings) -> LocalSpeechToText:
    """The local recogniser, or ``LocalEngineUnavailable`` naming exactly what is missing. It never returns a substitute."""

    files, missing = locate(settings.model_dir, settings.whisper_size, diarization=settings.diarization)

    if files is None:
        raise LocalEngineUnavailable(missing)

    numpy, sherpa_onnx = _libraries()

    try:
        transcriber = SherpaWhisper(numpy, sherpa_onnx, files, threads=settings.threads)

        if settings.warm_up:
            transcriber.warm_up("")

        diarizer = SherpaDiarizer(
            numpy, sherpa_onnx, files, threshold=settings.diarization_threshold or default_threshold(files), threads=settings.threads,
            expected_speakers=settings.diarization_expected_speakers,
        ) if settings.diarization else None
    except LocalEngineUnavailable:
        raise
    except Exception:  # noqa: BLE001
        raise LocalEngineUnavailable(["A local speech model could not be loaded (the files may be damaged or for another version). Fetch them again."]) from None

    def new_segmenter() -> SpeechSegmenter:
        return SherpaVad(numpy, sherpa_onnx, files.vad)

    return LocalSpeechToText(transcriber=transcriber, segmenter_factory=new_segmenter, diarizer=diarizer)
