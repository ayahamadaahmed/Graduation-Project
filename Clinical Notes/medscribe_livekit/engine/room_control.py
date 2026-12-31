"""RoomControl: MedMind's side of the room (the LiveKit server API, loopback only in Phase 0).

LiveKit checks a token only when a participant connects: an expired token does not disconnect anyone already in the room, and a token that
is still valid can be used to come back after a removal. So revocation is enforced here, actively:

* ``create_room`` -- rooms exist only when MedMind creates them (auto_create is off), with at most 3 participants
  (doctor, patient, the notes intake);
* ``remove_participant`` -- ends a revoked participant's connection now;
* the intake's guard (``LiveKitIntake.enforce``) removes any participant whose grant MedMind no longer confirms, on every tick, which also
  catches a rejoin with an old, still-unexpired token.
"""

from __future__ import annotations

from typing import List

from livekit import api as lk

from .livekit_local import require_loopback

MAX_PARTICIPANTS = 3


class RoomControl:
    def __init__(self, http_url: str, api_key: str, api_secret: str, *, allow_remote: bool = False) -> None:
        if not api_key or not api_secret:
            raise ValueError("key pair missing")
        # Loopback only by default (the tested setting). A LiveKit server elsewhere needs the deployment's explicit opt-in (allow_remote).
        self._url = http_url if allow_remote else require_loopback(http_url)
        self._key, self._secret = api_key, api_secret
        self._api: lk.LiveKitAPI | None = None

    async def __aenter__(self) -> "RoomControl":
        self._api = lk.LiveKitAPI(self._url, self._key, self._secret)
        return self

    async def __aexit__(self, *exc) -> None:
        if self._api is not None:
            await self._api.aclose()
            self._api = None

    @property
    def _room(self):
        if self._api is None:
            raise RuntimeError("use RoomControl as an async context manager")
        return self._api.room

    async def create_room(self, name: str, max_participants: int = MAX_PARTICIPANTS, empty_timeout_s: int = 300) -> None:
        await self._room.create_room(lk.CreateRoomRequest(name=name, max_participants=max_participants, empty_timeout=empty_timeout_s,
                                                          departure_timeout=20))

    async def delete_room(self, name: str) -> None:
        await self._room.delete_room(lk.DeleteRoomRequest(room=name))

    async def identities(self, name: str) -> List[str]:
        res = await self._room.list_participants(lk.ListParticipantsRequest(room=name))
        return sorted(p.identity for p in res.participants)

    async def remove_participant(self, name: str, identity: str) -> bool:
        try:
            await self._room.remove_participant(lk.RoomParticipantIdentity(room=name, identity=identity))
            return True
        except Exception:
            return False       # already gone
