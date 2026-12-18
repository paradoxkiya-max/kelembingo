"""Withdrawal cooldown defaults to 1 hour; setting 0 disables the cooldown."""

import asyncio
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from handlers.bot_content import _CONFIG_DEFAULTS  # noqa: E402
from handlers.user_manager import UserManager  # noqa: E402


class FakeSnapshot:
    def __init__(self, doc_id, data):
        self.id = doc_id
        self._data = data
        self.exists = data is not None

    def to_dict(self):
        return dict(self._data) if self._data is not None else None


class FakeDocumentRef:
    def __init__(self, store, doc_id):
        self.store = store
        self.id = doc_id

    def get(self):
        return FakeSnapshot(self.id, self.store.get(self.id))


class FakeQuery:
    def __init__(self, store, filters=None, limit_n=None):
        self.store = store
        self.filters = list(filters or [])
        self.limit_n = limit_n

    def where(self, field, op, value):
        return FakeQuery(self.store, self.filters + [(field, op, value)], self.limit_n)

    def limit(self, n):
        return FakeQuery(self.store, self.filters, n)

    def get(self):
        rows = []
        for doc_id, data in self.store.items():
            if all(op == "==" and data.get(field) == value for field, op, value in self.filters):
                rows.append(FakeSnapshot(doc_id, data))
        if self.limit_n is not None:
            rows = rows[: self.limit_n]
        return rows


class FakeCollection(FakeQuery):
    def document(self, doc_id):
        return FakeDocumentRef(self.store, doc_id)


class FakeDB:
    def __init__(self):
        now = datetime.now(tz=timezone.utc)
        self.collections = {
            "users": {
                "123": {
                    "user_id": 123,
                    "phone": "+251900000000",
                    "registered": True,
                    "play_wallet": 500,
                    "created_at": now - timedelta(days=2),
                }
            },
            "deposits": {
                "dep-1": {
                    "userId": "123",
                    "status": "approved",
                    "amount": 100,
                }
            },
            "withdrawals": {
                "wd-1": {
                    "userId": "123",
                    "status": "approved",
                    "amount": 50,
                    "createdAt": now - timedelta(minutes=10),
                    "processedAt": now - timedelta(minutes=10),
                }
            },
            "bot_content": {},
        }

    def collection(self, name):
        return FakeCollection(self.collections.setdefault(name, {}))


async def run_checks():
    assert _CONFIG_DEFAULTS["cfg_withdraw_cooldown_hours"] == 1

    db = FakeDB()
    manager = UserManager(db)

    # Missing saved config uses the 1 hour default.
    default_result = await manager.validate_withdrawal(123, 50)
    assert default_result["ok"] is False, default_result
    assert default_result["error"] == "cooldown", default_result
    assert default_result["hours"] == 1, default_result

    # Explicit 1 hour still blocks a withdrawal made 10 minutes ago.
    db.collections["bot_content"]["cfg_withdraw_cooldown_hours"] = {"content": "1"}
    one_hour = await manager.validate_withdrawal(123, 50)
    assert one_hour["ok"] is False and one_hour["error"] == "cooldown", one_hour
    assert one_hour["hours"] == 1, one_hour

    # 0 hours means no rate limit/cooldown.
    db.collections["bot_content"]["cfg_withdraw_cooldown_hours"] = {"content": "0"}
    disabled = await manager.validate_withdrawal(123, 50)
    assert disabled == {"ok": True}, disabled

    admin = (ROOT / "dashboard-react/client/src/pages/admin/AdminDashboard.tsx").read_text(encoding="utf-8")
    assert '{ key: "cfg_withdraw_cooldown_hours"' in admin
    cooldown_setting = admin[admin.index('key: "cfg_withdraw_cooldown_hours"'):]
    cooldown_setting = cooldown_setting[: cooldown_setting.index("}")]
    assert 'defaultValue: "1"' in cooldown_setting, cooldown_setting
    assert "Set 0 to disable" in cooldown_setting, cooldown_setting


asyncio.run(run_checks())
print("Withdrawal cooldown 1h default / 0 disables check: PASS")
