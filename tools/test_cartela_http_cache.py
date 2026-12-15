"""The 500-card payload is immutable per layout version, so it must be cacheable.

Serving 123 KB on every picker open is wasteful for players on slow mobile
connections. The endpoints advertise a strong ETag and revalidate with 304.
"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

db_path = os.path.join(tempfile.mkdtemp(), "cartela-cache-test.sqlite3")
os.environ["DATABASE_URL"] = f"sqlite:///{db_path}"
os.environ["GAME_ENGINE_ENABLED"] = "false"
os.environ["RENDER_API_ONLY"] = "false"
os.environ["BOT_TOKEN"] = "test-token"
os.environ["ADMIN_PASSWORD"] = "test-password"

from fastapi.testclient import TestClient
from startup_state import mark_database_ready
from api.admin_api import app

with TestClient(app) as client:
    mark_database_ready()

    first = client.get("/api/cartelas")
    assert first.status_code == 200, first.text
    assert first.headers.get("cache-control", "").startswith("public"), first.headers
    etag = first.headers.get("etag")
    assert etag, first.headers
    assert first.json()["count"] == 500, first.json()["count"]

    cached = client.get("/api/cartelas", headers={"If-None-Match": etag})
    assert cached.status_code == 304, cached.status_code
    assert cached.content == b"", "a 304 must not carry the payload"

    weak = client.get("/api/cartelas", headers={"If-None-Match": f'W/{etag}'})
    assert weak.status_code == 304, weak.status_code

    stale = client.get("/api/cartelas", headers={"If-None-Match": '"something-else"'})
    assert stale.status_code == 200 and stale.json()["count"] == 500

    single = client.get("/api/cartelas/7")
    assert single.status_code == 200, single.text
    single_etag = single.headers.get("etag")
    assert single_etag and single_etag != etag, (single_etag, etag)

    revalidated = client.get("/api/cartelas/7", headers={"If-None-Match": single_etag})
    assert revalidated.status_code == 304

    # A different card must never be served from card 7's validator.
    other = client.get("/api/cartelas/8", headers={"If-None-Match": single_etag})
    assert other.status_code == 200
    assert other.json()["cartela"]["number"] == 8

print("cartela HTTP cache contract check: PASS")
