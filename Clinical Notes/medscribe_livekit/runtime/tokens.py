"""Room tokens for the Clinical Notes agent (the people's tokens are issued by the Backend's room access service)."""
from __future__ import annotations

from datetime import timedelta

from livekit import api as lk

from medscribe_livekit.engine.room_tokens import INTAKE_PREFIX, TOKEN_TTL, LiveKitTokenIssuer, TokenRefused, _intake_grants
from medscribe_livekit.engine.safe_log import register_sensitive
from medscribe_livekit.runtime.ports import AGENT_DISPLAY_NAME


def notes_agent_token(issuer: LiveKitTokenIssuer, room: str, identity: str, ttl: timedelta = TOKEN_TTL) -> str:
    """The AI participant: visible to everyone in the room under a plain display name, subscribe-only (it publishes nothing), one room, no admin power.
    It joins without any consent; it subscribes to audio only while the consent gate is capturing."""
    if not identity.startswith(INTAKE_PREFIX):
        raise TokenRefused("INTAKE_IDENTITY")
    token = (lk.AccessToken(issuer._key, issuer._secret).with_identity(identity).with_name(AGENT_DISPLAY_NAME)
             .with_grants(_intake_grants(room)).with_ttl(min(ttl, TOKEN_TTL)).to_jwt())
    register_sensitive(token)
    return token
