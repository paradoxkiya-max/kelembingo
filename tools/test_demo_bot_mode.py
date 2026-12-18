import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

db_path = os.path.join(tempfile.gettempdir(), "kelembingo-demo-bot-mode-test.sqlite3")
try:
    os.remove(db_path)
except FileNotFoundError:
    pass
os.environ["DATABASE_URL"] = f"sqlite:///{db_path}"
os.environ["GAME_ENGINE_ENABLED"] = "false"
os.environ["RENDER_API_ONLY"] = "false"
os.environ["ADMIN_AUTH_SECRET"] = "demo-bot-test-secret"
os.environ["ADMIN_USERNAME"] = "demo-admin"
os.environ["ADMIN_PASSWORD"] = "demo-password-123"
os.environ["BOT_TOKEN"] = ""
os.environ["ADMIN_BOT_TOKEN"] = ""
os.environ["SUPPORT_BOT_TOKEN"] = ""
os.environ["ADMIN_SUPPORT_BOT_TOKEN"] = ""
os.environ["ADMIN_TALK_BOT_TOKEN"] = ""

from startup_state import mark_database_ready
mark_database_ready()
from fastapi.testclient import TestClient
from api.admin_api import app, db, engine, _sync_demo_bots_tick
from game import demo_bots

client = TestClient(app)

login = client.post("/api/auth/login", json={"username": "demo-admin", "password": "demo-password-123"})
assert login.status_code == 200, login.text
headers = {"authorization": f"Bearer {login.json()['token']}"}

# Mode starts OFF and no demo users exist yet.
state = client.get("/api/admin/bot-mode", headers=headers)
assert state.status_code == 200, state.text
assert state.json()["enabled"] is False, state.text
assert state.json()["max_bots"] == 100
assert state.json()["stakes"] == [10, 20]
assert not [u for u in db.collection("users").get() if (u.to_dict() or {}).get("is_demo_bot")]

# Turn Bot Mode ON: provisions up to 100 demo accounts and seeds both stakes.
on = client.post("/api/admin/bot-mode", headers=headers, json={"enabled": True})
assert on.status_code == 200, on.text
assert on.json()["enabled"] is True
assert client.get("/api/admin/bot-mode", headers=headers).json()["enabled"] is True

demo_users = [u for u in db.collection("users").get() if (u.to_dict() or {}).get("is_demo_bot")]
assert len(demo_users) == 100, len(demo_users)
assert all((u.to_dict() or {}).get("registered") for u in demo_users)
demo_ids = {str(u.id) for u in demo_users}

# Both stake 10 and 20 rounds have demo players, capped at 100 unique accounts.
for _ in range(15):
    client_port = None
    import asyncio
    asyncio.run(_sync_demo_bots_tick())

rounds = [r.to_dict() for r in db.collection("rounds").get()]
active = [r for r in rounds if r.get("status") in ("selecting", "playing")]
players_by_stake = {}
seen_bot_ids = set()
for rd in active:
    stake = int(rd.get("stake") or 0)
    for uid, info in (rd.get("players") or {}).items():
        if info.get("is_demo_bot") or uid in demo_ids:
            players_by_stake.setdefault(stake, set()).add(uid)
            seen_bot_ids.add(uid)
assert players_by_stake.get(10), players_by_stake
assert players_by_stake.get(20), players_by_stake
assert len(seen_bot_ids) <= 100, len(seen_bot_ids)
assert len(players_by_stake[10]) + len(players_by_stake[20]) <= 100
# Ensure every demo player is a real user document and got cards.
for rd in active:
    assert int(rd.get("player_count") or 0) == sum(
        len((info or {}).get("cartelas") or []) for info in (rd.get("players") or {}).values()
    ), rd

# Demo accounts are hidden from real admin user lists.
admin_users = client.get("/api/users", headers=headers)
assert admin_users.status_code == 200, admin_users.text
assert all(not (u or {}).get("is_demo_bot") for u in admin_users.json().get("users", []))

# Turn Bot Mode OFF: demo players disappear from selecting rounds and stop joining.
off = client.post("/api/admin/bot-mode", headers=headers, json={"enabled": False})
assert off.status_code == 200, off.text
assert off.json()["enabled"] is False
assert client.get("/api/admin/bot-mode", headers=headers).json()["enabled"] is False
for _ in range(3):
    import asyncio
    asyncio.run(_sync_demo_bots_tick())
for rd in [r.to_dict() for r in db.collection("rounds").get()]:
    if rd.get("status") == "selecting":
        assert not [
            uid for uid, info in (rd.get("players") or {}).items()
            if (info or {}).get("is_demo_bot") or uid in demo_ids
        ], rd

print("PASS: admin Bot Mode demo players for stakes 10 and 20")
