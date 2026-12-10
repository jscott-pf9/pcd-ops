"""User menu → Preferences: saved per Keystone user, returned with the session."""
from tests.conftest import CSRF


def test_preferences_default_save_and_session(admin):
    got = admin.get("/api/preferences").json()
    assert got["theme"] == "system"
    assert got["account"]["user"] == "alice" and got["account"]["roles"] == ["admin"]
    assert admin.get("/api/auth/session").json()["theme"] == "system"

    assert admin.put("/api/preferences", json={"theme": "dark"}).status_code == 403  # CSRF header
    r = admin.put("/api/preferences", headers=CSRF, json={"theme": "dark"})
    assert r.status_code == 200 and r.json()["theme"] == "dark"
    assert admin.get("/api/auth/session").json()["theme"] == "dark"
    assert admin.get("/api/preferences").json()["theme"] == "dark"

    assert admin.put("/api/preferences", headers=CSRF, json={"theme": "neon"}).status_code == 422


def test_preferences_need_login(client):
    assert client.get("/api/preferences").status_code == 401
