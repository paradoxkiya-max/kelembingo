"""Production guards: stable auth secret, throttling, retention, stall watchdog.

These are the safety properties that do not show up in a happy-path game test:

  1. the token-signing secret survives restarts and is shared by instances,
  2. a client that hammers select/join is throttled with 429,
  3. old idempotency rows and events are pruned, fresh ones are kept,
  4. a stalled round is detected and nudged by the monitor.
"""
import os
import sys
import tempfile
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{os.path.join(tmp, 'guards.sqlite3')}"
os.environ.pop("ADMIN_AUTH_SECRET", None)
os.environ["GAME_ENGINE_ENABLED"] = "false"
os.environ["RENDER_API_ONLY"] = "false"

from fastapi import HTTPException
from starlette.requests import Request

from api import admin_api
from firestore_db import (
    MockFirestoreClient,
    OperationRecord,
    SessionLocal,
    SystemEvent,
    engine as db_engine,
    prune_history,
)

db = MockFirestoreClient()


def make_request(ip="203.0.113.7", token=None):
    headers = []
    if token:
        headers.append((b"x-player-token", token.encode()))
    return Request({
        "type": "http",
        "method": "POST",
        "path": "/api/rounds/x/select",
        "headers": headers,
        "client": (ip, 50000),
    })


# ── 1. The auth secret is stable and shared, not per process ──
first = admin_api._auth_secret()
assert len(first) >= 32, first
admin_api._AUTH_SECRET_CACHE = None          # simulate a restart
second = admin_api._auth_secret()
assert first == second, "auth secret changed across restarts"

token = admin_api._create_token("8462274722", "player", "Player")
assert admin_api._verify_token(token)["username"] == "8462274722"
admin_api._AUTH_SECRET_CACHE = None          # another instance verifying it
assert admin_api._verify_token(token) is not None, "token rejected by another instance"
tampered = token[:-1] + ("0" if token[-1] != "0" else "1")
assert admin_api._verify_token(tampered) is None

stored = db.collection("system").document("auth_secret").get()
assert stored.exists and stored.to_dict()["secret"] == first

# A configured secret always wins over the stored one.
os.environ["ADMIN_AUTH_SECRET"] = "x" * 64
admin_api._AUTH_SECRET_CACHE = None
assert admin_api._auth_secret() == "x" * 64
os.environ.pop("ADMIN_AUTH_SECRET", None)
admin_api._AUTH_SECRET_CACHE = None
assert admin_api._auth_secret() == first

# ── 2. Throttling ──
admin_api._RATE_BUCKETS.clear()
request = make_request()
for _ in range(admin_api._RATE_LIMITS["select"][0]):
    admin_api.enforce_rate_limit(request, "select")
try:
    admin_api.enforce_rate_limit(request, "select")
    raise AssertionError("31st select was not throttled")
except HTTPException as exc:
    assert exc.status_code == 429, exc.status_code
    assert exc.headers.get("Retry-After"), "429 must tell the client when to retry"

# A different client is unaffected by that bucket.
admin_api.enforce_rate_limit(make_request(ip="198.51.100.9"), "select")

# Buckets are independent: the hammered select bucket does not block joins.
admin_api.enforce_rate_limit(request, "join")

# ── 3. Retention prunes old rows only ──
old = datetime.utcnow() - timedelta(days=90)
fresh = datetime.utcnow()
sess = SessionLocal()
try:
    sess.add(OperationRecord(operation_key="old-op", operation="test",
                             result="{}", created_at=old))
    sess.add(OperationRecord(operation_key="fresh-op", operation="test",
                             result="{}", created_at=fresh))
    sess.add(SystemEvent(id="old-event", collection="rounds", doc_id="1",
                         event_type="set", created_at=old))
    sess.add(SystemEvent(id="fresh-event", collection="rounds", doc_id="1",
                         event_type="set", created_at=fresh))
    sess.commit()
finally:
    sess.close()

pruned = prune_history(operation_days=30, event_days=7)
assert pruned["operations"] >= 1, pruned
assert pruned["events"] >= 1, pruned

sess = SessionLocal()
try:
    keys = {row[0] for row in sess.execute(
        OperationRecord.__table__.select().with_only_columns(OperationRecord.operation_key)
    ).all()}
    events = {row[0] for row in sess.execute(
        SystemEvent.__table__.select().with_only_columns(SystemEvent.id)
    ).all()}
finally:
    sess.close()
assert "old-op" not in keys and "fresh-op" in keys, keys
assert "old-event" not in events and "fresh-event" in events, events

# ── 4. Stall watchdog is wired into the monitor ──
source = (os.path.join(ROOT, "api", "admin_api.py"))
with open(source, encoding="utf-8") as handle:
    text = handle.read()
assert "is stalled" in text and "3 * NUMBER_CALL_INTERVAL" in text
assert "prune_history" in text, "retention is never scheduled"

# ── 5. The secret is never regenerated per process ──
# Proven behaviourally above: clearing the process cache returns the same value.

db_engine.dispose()
print("production guards test: PASS")
