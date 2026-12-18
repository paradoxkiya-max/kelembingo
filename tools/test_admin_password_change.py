import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

db_path = os.path.join(tempfile.gettempdir(), "kelembingo-admin-password-test.sqlite3")
try:
    os.remove(db_path)
except FileNotFoundError:
    pass
os.environ["DATABASE_URL"] = f"sqlite:///{db_path}"
os.environ["GAME_ENGINE_ENABLED"] = "false"
os.environ["RENDER_API_ONLY"] = "false"
os.environ["ADMIN_AUTH_SECRET"] = "password-test-secret"
os.environ["ADMIN_USERNAME"] = "test-admin"
os.environ["ADMIN_PASSWORD"] = "old-password-123"
os.environ["BOT_TOKEN"] = ""
os.environ["ADMIN_BOT_TOKEN"] = ""
os.environ["SUPPORT_BOT_TOKEN"] = ""
os.environ["ADMIN_SUPPORT_BOT_TOKEN"] = ""
os.environ["ADMIN_TALK_BOT_TOKEN"] = ""

from startup_state import mark_database_ready
mark_database_ready()
from fastapi.testclient import TestClient
from api.admin_api import app, PROTECTED_DB_COLLECTIONS

client = TestClient(app)

login = client.post("/api/auth/login", json={"username": "test-admin", "password": "old-password-123"})
assert login.status_code == 200, login.text
token = login.json()["token"]
assert login.json()["role"] == "super_admin"
headers = {"authorization": f"Bearer {token}"}

assert "admin_credentials" in PROTECTED_DB_COLLECTIONS

# Wrong current password is rejected.
wrong = client.post("/api/admin/change-password", headers=headers, json={
    "current_password": "nope",
    "new_password": "new-password-456",
})
assert wrong.status_code == 400, wrong.text

# Short or identical new passwords are rejected.
short = client.post("/api/admin/change-password", headers=headers, json={
    "current_password": "old-password-123",
    "new_password": "short",
})
assert short.status_code == 400, short.text
same = client.post("/api/admin/change-password", headers=headers, json={
    "current_password": "old-password-123",
    "new_password": "old-password-123",
})
assert same.status_code == 400, same.text

changed = client.post("/api/admin/change-password", headers=headers, json={
    "current_password": "old-password-123",
    "new_password": "new-password-456",
})
assert changed.status_code == 200 and changed.json().get("ok") is True, changed.text

# The stored override is authoritative: the old env password stops working and
# the new password signs in with the same role and display name.
old_login = client.post("/api/auth/login", json={"username": "test-admin", "password": "old-password-123"})
assert old_login.status_code == 401, old_login.text
new_login = client.post("/api/auth/login", json={"username": "test-admin", "password": "new-password-456"})
assert new_login.status_code == 200, new_login.text
assert new_login.json()["role"] == "super_admin"
assert new_login.json()["display_name"] == "Super Admin"

# Unauthenticated callers cannot change the password.
unauth = client.post("/api/admin/change-password", json={
    "current_password": "new-password-456",
    "new_password": "another-password-789",
})
assert unauth.status_code == 401, unauth.text

print("PASS: admin dashboard password change")
