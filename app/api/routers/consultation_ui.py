"""Minimal Doctor / Patient browser pages for testing the online consultation with a real LiveKit server. DISABLED BY DEFAULT.

    GET /consultation-ui/doctor        the doctor's page (paste a staff token; consent; join; transcript; correct a speaker; end)
    GET /consultation-ui/patient       the patient's page (credentials in the URL FRAGMENT; consent; join)
    GET /consultation-ui/{file}        its scripts / style / the vendored livekit-client build (a fixed list; nothing else is ever served)

Locks: the route registry entry is ``enabled=()``; CONSULTATION_ROOM_ENABLED (default false) answers one 404 first. The pages hold no secret and no
patient data; they call the room routes, which do their own authentication. Static, read-only, no user input reaches the file system (a fixed
allow-list maps a name to a file)."""
from __future__ import annotations

from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response

from app.core.config import Settings, get_settings

STATIC = Path(__file__).resolve().parents[2] / "static" / "consultation"

FILES = {
    "doctor": ("doctor.html", "text/html; charset=utf-8"),
    "patient": ("patient.html", "text/html; charset=utf-8"),
    "common.js": ("common.js", "text/javascript; charset=utf-8"),
    "doctor.js": ("doctor.js", "text/javascript; charset=utf-8"),
    "patient.js": ("patient.js", "text/javascript; charset=utf-8"),
    "style.css": ("style.css", "text/css; charset=utf-8"),
    "livekit-client.umd.js": ("livekit-client.umd.js", "text/javascript; charset=utf-8"),
}
# scripts only from this origin; the page talks to this origin (the API) and to the LiveKit server (websocket / http); no framing
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; media-src 'self' blob:; "
       "connect-src 'self' ws: wss: http: https:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")


def ui_gate(settings: Annotated[Settings, Depends(get_settings)]) -> None:
    if not settings.consultation_room_enabled:
        raise HTTPException(status_code=404, detail={"code": "CONSULTATION_ROOM_DISABLED", "message": "Not found."})


router = APIRouter(prefix="/consultation-ui", tags=["consultation test pages (disabled)"], dependencies=[Depends(ui_gate)])


@router.get("/{asset}", include_in_schema=False)
def asset(asset: str) -> Response:
    entry = FILES.get(asset)
    if entry is None:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "Not found."})
    name, media = entry
    return Response(content=(STATIC / name).read_bytes(), media_type=media,
                    headers={"Content-Security-Policy": CSP, "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                             "Referrer-Policy": "no-referrer", "Permissions-Policy": "microphone=(self)"})
