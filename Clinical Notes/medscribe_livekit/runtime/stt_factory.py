"""The speech-to-text port of a live consultation, chosen by the deployment (never by a request).

``MEDMIND_STT`` = ``synthetic`` (tests and offline demos: scripted lines, deployment "simulated") | ``elevenlabs`` | ``deepgram`` | ``hamsa`` (the existing
Clinical Notes provider adapters, composed exactly as ``scripts/serve_clinical_ai.py`` composes them). The three providers are EXTERNAL: audio leaves this
computer, so they need ``MEDMIND_STT_ALLOW_EXTERNAL=yes`` here AND each adapter's OWN privacy gate open. Those gates are not weakened: with real patient audio
they stay closed (``closed_because()`` says why) and the agent reports speech-to-text as unavailable. The only route the adapters open is the graduation demo
(fictional consultations spoken by consenting team members), which needs that provider's own ``*_DEMO_AUTHORIZED=yes``. Keys are read from the process
environment at the moment of a request; nothing here logs or returns one.

ELEVENLABS is the primary with Scribe v2 MEDICAL (``MEDMIND_ELEVENLABS_MODEL`` may name ``scribe_v2`` instead). ``MEDMIND_STT_BACKUP=deepgram`` adds Deepgram
Nova-3 Multilingual as the backup for a piece ElevenLabs could not answer; it needs Deepgram's own key and authorisation, and is not used without them.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Callable, List, Mapping, Optional

PROVIDERS = ("synthetic", "elevenlabs", "deepgram", "hamsa")

_DEMO_VARS = {"hamsa": "HAMSA_DEMO_AUTHORIZED", "deepgram": "CLINICAL_NOTES_DEEPGRAM_DEMO_AUTHORIZED", "elevenlabs": "ELEVENLABS_DEMO_AUTHORIZED"}
BACKUPS = ("", "none", "deepgram")
ELEVENLABS_LIVE_MODEL = "scribe_v2_medical"      # the clinical model; ``ElevenLabsPieceOptions`` alone would default to the general one
LIVE_PIECE_TIMEOUT_S = 20.0                      # one piece is at most 10 s of speech: a live call does not wait a minute for it

_KEY_VARS = {"hamsa": "HAMSA_API_KEY", "deepgram": "CLINICAL_NOTES_DEEPGRAM_API_KEY", "elevenlabs": "ELEVENLABS_API_KEY"}


class SttConfigError(RuntimeError):
    """A short, fixed message: never a key, a URL or a value."""


@dataclass(frozen=True)
class SttChoice:
    port: Any
    external: bool
    provider: str
    backup: Optional[str] = None

    def report_reasons(self) -> tuple:
        """Codes about how the speech was recognised, for the transcript's completeness report."""
        ask = getattr(getattr(self.port, "transcriber", None), "report_reasons", None)
        return tuple(ask()) if callable(ask) else ()

    def closed_reasons(self) -> List[str]:
        """Why the provider cannot take audio right now (the adapter's own gate); empty when it can. Presence checks only."""
        gate = getattr(self.port, "closed_because", None)
        if gate is None:
            return []
        try:
            return [str(r) for r in (gate() or [])]
        except Exception:  # noqa: BLE001
            return ["gate_check_failed"]


def _flag(env: Mapping[str, str], name: str) -> bool:
    return (env.get(name) or "").strip().lower() == "yes"


def build_stt(env: Optional[Mapping[str, str]] = None, *, scripted: Optional[Callable[[], Any]] = None) -> SttChoice:
    env = os.environ if env is None else env
    name = (env.get("MEDMIND_STT") or "").strip().lower()
    if name not in PROVIDERS:
        raise SttConfigError("MEDMIND_STT must be one of: " + ", ".join(PROVIDERS))
    if name == "synthetic":
        if scripted is None:
            raise SttConfigError("the synthetic recogniser is available to tests only")
        return SttChoice(scripted(), False, "synthetic")
    if not _flag(env, "MEDMIND_STT_ALLOW_EXTERNAL"):
        raise SttConfigError("an external speech-to-text provider needs MEDMIND_STT_ALLOW_EXTERNAL=yes")
    backup = (env.get("MEDMIND_STT_BACKUP") or "").strip().lower()
    if backup not in BACKUPS or (backup == "deepgram" and name != "elevenlabs"):
        raise SttConfigError("MEDMIND_STT_BACKUP is deepgram (with MEDMIND_STT=elevenlabs) or empty")
    model = (env.get("MEDMIND_ELEVENLABS_MODEL") or "").strip() or ELEVENLABS_LIVE_MODEL
    if name == "elevenlabs" and model not in ("scribe_v2_medical", "scribe_v2"):
        raise SttConfigError("MEDMIND_ELEVENLABS_MODEL must be scribe_v2_medical or scribe_v2")
    demo = _flag(env, _DEMO_VARS[name])
    key_var = _KEY_VARS[name]

    def provider() -> str:                       # read when a request is made, nowhere else
        return (env[key_var] or "").strip()

    def ready() -> Optional[str]:                # presence only
        return None if (env.get(key_var) or "").strip() else f"{key_var} is not set in this process."

    if name == "hamsa":
        from medscribe.adapters.hamsa_stt import HamsaOptions, HamsaSettings
        from medscribe_live.hamsa_pipeline import build_hamsa_stt
        from medscribe_live.hamsa_transport import HamsaWebSocketTransport

        port = build_hamsa_stt(settings=HamsaSettings(enabled=True, contract_verified=True, graduation_demo=demo),
                               transport=HamsaWebSocketTransport(provider, auth="query", ready=ready, timeout_seconds=30.0), options=HamsaOptions())
    elif name == "deepgram":
        from medscribe.adapters.deepgram_stt import DeepgramOptions, DeepgramSettings
        from medscribe_live.deepgram_pipeline import build_deepgram_stt
        from medscribe_live.deepgram_transport import DeepgramHttpTransport

        port = build_deepgram_stt(settings=DeepgramSettings(enabled=True, contract_verified=True, graduation_demo=demo),
                                  transport=DeepgramHttpTransport(provider, ready=ready, timeout_seconds=30.0), options=DeepgramOptions())
    elif backup == "deepgram":
        return SttChoice(_elevenlabs_with_deepgram(env, model, demo, provider, ready), True, name, backup)
    else:
        from medscribe.adapters.elevenlabs_pieces import ElevenLabsPieceOptions
        from medscribe.adapters.elevenlabs_stt import ElevenLabsSettings
        from medscribe_live.elevenlabs_pipeline import build_elevenlabs_pieces_stt
        from medscribe_live.elevenlabs_transport import ElevenLabsHttpTransport

        port = build_elevenlabs_pieces_stt(settings=ElevenLabsSettings(enabled=True, contract_verified=True, graduation_demo=demo),
                                           transport=ElevenLabsHttpTransport(provider, ready=ready, timeout_seconds=LIVE_PIECE_TIMEOUT_S), options=ElevenLabsPieceOptions(model=model))
    return SttChoice(port, True, name)


def _elevenlabs_with_deepgram(env: Mapping[str, str], model: str, demo: bool, provider: Callable[[], str], ready: Callable[[], Optional[str]]) -> Any:
    """The same speech pipeline as with one provider; only the recogniser of each piece is the pair. Deepgram's language codes are used because they tell
    the code-switching mode from Auto; ElevenLabs sends no language for either, exactly as before."""
    from medscribe.adapters.deepgram_stt import LANGUAGE_CODES, DeepgramOptions, DeepgramSegmentTranscriber, DeepgramSettings
    from medscribe.adapters.elevenlabs_pieces import NOTES, SEGMENT_MAX_MS, ElevenLabsPieceOptions, ElevenLabsSegmentTranscriber
    from medscribe.adapters.elevenlabs_stt import ElevenLabsSettings
    from medscribe.adapters.energy_segmenter import EnergySpeechSegmenter
    from medscribe.adapters.local_stt import LocalSpeechToText
    from medscribe_live.deepgram_transport import DeepgramHttpTransport
    from medscribe_live.elevenlabs_transport import ElevenLabsHttpTransport
    from medscribe_livekit.runtime.stt_fallback import FallbackSegmentTranscriber

    key = _KEY_VARS["deepgram"]

    def backup_ready() -> Optional[str]:
        return None if (env.get(key) or "").strip() else f"{key} is not set in this process."

    primary = ElevenLabsSegmentTranscriber(ElevenLabsSettings(enabled=True, contract_verified=True, graduation_demo=demo),
                                           transport=ElevenLabsHttpTransport(provider, ready=ready, timeout_seconds=LIVE_PIECE_TIMEOUT_S),
                                           options=ElevenLabsPieceOptions(model=model))
    # the backup's key is part of its gate: without it Deepgram is never tried, and the primary's own failure is what is reported
    backup = DeepgramSegmentTranscriber(DeepgramSettings(enabled=backup_ready() is None, contract_verified=True, graduation_demo=_flag(env, _DEMO_VARS["deepgram"])),
                                        transport=DeepgramHttpTransport(lambda: (env[key] or "").strip(), ready=backup_ready, timeout_seconds=LIVE_PIECE_TIMEOUT_S),
                                        options=DeepgramOptions())
    pair = FallbackSegmentTranscriber(primary, backup)
    return LocalSpeechToText(transcriber=pair, segmenter_factory=lambda: EnergySpeechSegmenter(max_span_ms=SEGMENT_MAX_MS), call_timeout_seconds=300.0,
                             provider="elevenlabs", deployment="external",
                             lead_notes=(*NOTES, "A piece ElevenLabs could not answer is sent to Deepgram Nova-3, when that provider is authorised too."),
                             gate=pair.closed_because, max_span_ms=SEGMENT_MAX_MS, language_codes=LANGUAGE_CODES)
