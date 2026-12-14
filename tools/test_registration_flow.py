"""Regression checks for Telegram registration persistence and retries."""

import asyncio
import os
import sys
import tempfile
from pathlib import Path

tmp = tempfile.TemporaryDirectory(prefix="aki-registration-")
os.environ["DATABASE_URL"] = f"sqlite:///{Path(tmp.name) / 'registration.sqlite3'}"
os.environ["RENDER_API_ONLY"] = "false"
os.environ["COMBINED_SERVICE"] = "false"
os.environ["USE_GATEWAY"] = "false"
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from firestore_db import MockFirestoreClient
from handlers.user_manager import UserManager
from settlement import register_user as settle_registration


async def run_checks():
    db = MockFirestoreClient()
    manager = UserManager(db)

    user_id = 700000000001
    phone = "+251973634455"

    # Reproduce an old cached failure, then ensure a fresh Telegram update can
    # repair the registration and create the missing user row atomically.
    old_result = settle_registration(
        db,
        user_id,
        "Paradox",
        phone,
        idempotency_key=f"registration:{user_id}:{phone}",
    )
    assert old_result == {"ok": False, "error": "user_not_found"}

    result = await manager.register_user(
        user_id,
        "Paradox",
        phone,
        idempotency_key=f"telegram-registration:{user_id}:101",
    )
    user = await manager.get_user(user_id)
    assert result.get("ok")
    assert user and user.get("registered") is True and user.get("phone") == phone
    assert float(user.get("play_wallet", 0)) == 10
    assert await manager.is_registered(user_id)

    # Replayed update and a second contact update must never award the bonus twice.
    await manager.register_user(
        user_id,
        "Paradox",
        phone,
        idempotency_key=f"telegram-registration:{user_id}:101",
    )
    await manager.register_user(
        user_id,
        "Paradox",
        phone,
        idempotency_key=f"telegram-registration:{user_id}:102",
    )
    user = await manager.get_user(user_id)
    assert float(user.get("play_wallet", 0)) == 10

    # Legacy phone-only users count as registered and are not bonus-credited again.
    legacy_id = 700000000002
    db.collection("users").document(str(legacy_id)).set({
        "user_id": legacy_id,
        "first_name": "Legacy",
        "play_wallet": 25,
        "phone": "+251900000001",
        "registered": False,
    })
    legacy_result = await manager.register_user(
        legacy_id,
        "Legacy",
        "+251900000001",
        idempotency_key=f"telegram-registration:{legacy_id}:201",
    )
    legacy = await manager.get_user(legacy_id)
    assert legacy_result.get("ok")
    assert legacy and legacy.get("registered") is True
    assert float(legacy.get("play_wallet", 0)) == 25
    assert await manager.is_registered(legacy_id)


if __name__ == "__main__":
    asyncio.run(run_checks())
    print("Registration persistence regression checks: PASS")
