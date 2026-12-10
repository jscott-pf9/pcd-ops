"""User menu → Preferences: the signed-in user's own choices (the theme today), saved per
Keystone user ID in preferences.json in the state dir, so they follow the user to any browser.
Not app settings: those are the Settings page's, the same for everyone."""
import threading
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel

from app.appliance import connection as pcd
from app.appliance import keystone, state, web_auth

router = APIRouter(prefix="/preferences", tags=["preferences"])

FILE = "preferences.json"
DEFAULTS = {"theme": "system"}
_lock = threading.Lock()


def get(user_id: str) -> dict:
    """A user's preferences, defaults filled in."""
    return {**DEFAULTS, **((state.read_json(FILE) or {}).get(user_id) or {})}


class PreferencesUpdate(BaseModel):
    theme: Literal["system", "light", "dark"] | None = None


def _token(request: Request) -> keystone.Token:
    return request.state.session["token"]


@router.get("")
async def preferences(request: Request):
    """Your preferences, and who you are signed in as (user, project, roles, when the PCD token
    and the session end)."""
    tok, s, conn = _token(request), request.state.session, pcd.load()
    return {
        **get(tok.user_id),
        "account": {
            "user": tok.user_name, "user_id": tok.user_id,
            "project": tok.project_name or conn.project_label,
            "project_id": tok.project_id, "roles": sorted(tok.roles),
            "auth_url": conn.auth_url,
            "token_expires": tok.expires_at.isoformat(),
            "session_idle_hours": web_auth.IDLE_S // 3600,
            "session_max_hours": web_auth.MAX_S // 3600,
            "session_started": s["created"],
        },
    }


@router.put("")
async def save_preferences(body: PreferencesUpdate, request: Request):
    """Save your preferences (only the fields sent)."""
    uid = _token(request).user_id
    with _lock:
        data = state.read_json(FILE) or {}
        data[uid] = {**(data.get(uid) or {}), **body.model_dump(exclude_none=True)}
        state.write_json(FILE, data)
    return get(uid)
