"""RoomTokenIssuer: short-lived LiveKit room tokens for MedMind-verified participants (design sections 3 and 7).

LiveKit only carries media; it does not authenticate anyone. A token is signed only after ConsultationAccessService has run the join rule,
and it says only this:

* identity = the opaque grant id (never a name, phone, national id or MedMind id); no name, no metadata, no attributes;
* join exactly one room; publish the microphone only (no camera, no screen share, no data channel); subscribe to the room's audio;
* no room creation, listing, administration, recording, egress or ingress permission of any kind;
* lifetime = the shorter of TOKEN_TTL and the time left on the grant.

The key pair comes from the caller (process environment in M3: LIVEKIT dev mode on 127.0.0.1); never from a file, never logged.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

from livekit import api as lk

from .contracts import JoinGrant
from .safe_log import register_sensitive

TOKEN_TTL = timedelta(minutes=10)          # provisional
MIN_TTL = timedelta(seconds=30)


class TokenRefused(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _grants(room: str) -> lk.VideoGrants:
    return lk.VideoGrants(
        room_join=True, room=room,
        can_publish=True, can_publish_sources=["microphone"], can_subscribe=True,
        can_publish_data=False, can_update_own_metadata=False,
        room_create=False, room_list=False, room_record=False, room_admin=False, ingress_admin=False,
        hidden=False, recorder=False, agent=False,
    )


class LiveKitTokenIssuer:
    def __init__(self, api_key: str, api_secret: str) -> None:
        if not api_key or not api_secret:
            raise TokenRefused("KEY_PAIR_MISSING")      # never fall back to LIVEKIT_API_KEY / LIVEKIT_API_SECRET from the environment
        self._key, self._secret = api_key, api_secret
        register_sensitive(api_secret)

    def issue(self, grant: JoinGrant, room: str, now: datetime) -> str:
        left = grant.expires_at - now
        if left < MIN_TTL:
            raise TokenRefused("GRANT_EXPIRED")
        token = (
            lk.AccessToken(self._key, self._secret)
            .with_identity(grant.grant_id)
            .with_grants(_grants(room))
            .with_ttl(min(TOKEN_TTL, left))
            .to_jwt()
        )
        register_sensitive(token)
        return token


@dataclass(frozen=True)
class CheckedToken:
    identity: str
    room: str


def verify_room_token(token: str, api_key: str, api_secret: str, expected_room: str) -> CheckedToken:
    """What the room must accept, checked the same way the LiveKit server checks a token (HS256 with our key pair, expiry required, no
    leeway), plus our own shape rules. In M3 the LiveKit server itself is the authority; this is the unit-test stand-in."""
    if not api_key or not api_secret:
        raise TokenRefused("KEY_PAIR_MISSING")
    try:
        claims = lk.TokenVerifier(api_key, api_secret, leeway=timedelta(0)).verify(token)
    except Exception:
        raise TokenRefused("TOKEN_INVALID") from None
    v: Optional[lk.VideoGrants] = claims.video
    if not claims.identity or v is None:
        raise TokenRefused("TOKEN_INVALID")
    if v.room != expected_room or not v.room_join:
        raise TokenRefused("WRONG_ROOM")
    if claims.name or claims.metadata or claims.attributes:
        raise TokenRefused("TOKEN_CARRIES_PERSONAL_DATA")
    if (v.can_publish_sources or []) != ["microphone"] or v.can_publish_data or v.room_admin or v.room_record or v.room_create \
            or v.recorder or v.ingress_admin or v.room_list or v.agent or v.hidden:
        raise TokenRefused("TOKEN_TOO_POWERFUL")
    return CheckedToken(claims.identity, v.room)


# --- the notes intake (M3): subscribe-only, visible, one room ---
INTAKE_PREFIX = "in-"


def _intake_grants(room: str) -> lk.VideoGrants:
    return lk.VideoGrants(
        room_join=True, room=room,
        can_publish=False, can_publish_sources=[], can_subscribe=True,
        can_publish_data=False, can_update_own_metadata=False,
        room_create=False, room_list=False, room_record=False, room_admin=False, ingress_admin=False,
        hidden=False, recorder=False, agent=False,
    )


def issue_intake_token(issuer: LiveKitTokenIssuer, room: str, identity: str, ttl: timedelta = TOKEN_TTL) -> str:
    """The Clinical Notes intake joins as a visible participant that can only subscribe. It decides nothing about identity: it maps tracks
    through MedMind's grants. It subscribes to audio only while the ConsentGate is capturing."""
    if not identity.startswith(INTAKE_PREFIX):
        raise TokenRefused("INTAKE_IDENTITY")
    token = (
        lk.AccessToken(issuer._key, issuer._secret)
        .with_identity(identity)
        .with_grants(_intake_grants(room))
        .with_ttl(min(ttl, TOKEN_TTL))
        .to_jwt()
    )
    register_sensitive(token)
    return token
