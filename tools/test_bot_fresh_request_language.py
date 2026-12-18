"""Regression check: changing language or another top-level request ends the
interrupted conversation and starts fresh, so a language picker response is
never stored as the deposit name.
"""

import asyncio
import os
import sys
import tempfile
import warnings
from datetime import datetime
from pathlib import Path

warnings.filterwarnings("ignore")

tmp = tempfile.mkdtemp(prefix="aki-fresh-request-")
os.environ["DATABASE_URL"] = f"sqlite:///{Path(tmp) / 'fresh.sqlite3'}"
os.environ["BOT_TOKEN"] = "123456:TESTTOKEN"
os.environ["ADMIN_BOT_TOKEN"] = ""
os.environ["RENDER_API_ONLY"] = "false"
os.environ["COMBINED_SERVICE"] = "false"
os.environ["USE_GATEWAY"] = "false"
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import bot  # noqa: E402
from telegram import Update, User  # noqa: E402


async def run_checks():
    app = bot.create_application()
    calls = []

    async def fake_do_post(endpoint, data, **kwargs):
        calls.append((endpoint, dict(data), dict(kwargs)))
        if endpoint == "getMe":
            return {"id": 1, "is_bot": True, "first_name": "Test", "username": "testbot"}
        return {
            "message_id": 99,
            "date": int(datetime.now().timestamp()),
            "chat": {"id": 123, "type": "private"},
            "text": data.get("text", "ok"),
        }

    app.bot._do_post = fake_do_post
    app.bot._bot_user = User(id=1, is_bot=True, first_name="Test", username="testbot")
    app.bot._initialized = True
    app._initialized = True
    await bot.user_manager.get_or_create_user(123, "Test", "test")

    async def _admin_online():
        return True

    async def _noop_notify(*args, **kwargs):
        return None

    bot._is_admin_online = _admin_online
    bot._notify_admin_deposit = _noop_notify

    async def send_message(text):
        calls.clear()
        update = Update.de_json(
            {
                "update_id": 1,
                "message": {
                    "message_id": 10,
                    "date": int(datetime.now().timestamp()),
                    "chat": {"id": 123, "type": "private"},
                    "from": {"id": 123, "is_bot": False, "first_name": "Test"},
                    "text": text,
                    **(
                        {"entities": [{"offset": 0, "length": len(text), "type": "bot_command"}]}
                        if text.startswith("/")
                        else {}
                    ),
                },
            },
            app.bot,
        )
        await app.process_update(update)
        return [
            (endpoint, data)
            for endpoint, data, _ in calls
            if endpoint not in ("answerCallbackQuery", "deleteMessage")
        ]

    async def click(callback_data):
        calls.clear()
        update = Update.de_json(
            {
                "update_id": 2,
                "callback_query": {
                    "id": "cb1",
                    "from": {"id": 123, "is_bot": False, "first_name": "Test"},
                    "chat_instance": "ci",
                    "data": callback_data,
                    "message": {
                        "message_id": 50,
                        "date": int(datetime.now().timestamp()),
                        "chat": {"id": 123, "type": "private"},
                        "text": "menu",
                    },
                },
            },
            app.bot,
        )
        await app.process_update(update)
        return [
            (endpoint, data)
            for endpoint, data, _ in calls
            if endpoint not in ("answerCallbackQuery", "deleteMessage")
        ]

    async def start_deposit_to_name_step():
        calls.clear()
        sent = await send_message("/deposit")
        assert [endpoint for endpoint, _ in sent] == ["sendMessage"], sent
        chosen = await click("deposit_method_telebirr")
        assert [endpoint for endpoint, _ in chosen] == ["editMessageText"], chosen

    # 1. Reply-keyboard language button while waiting for the deposit name.
    await start_deposit_to_name_step()
    changed = await send_message("🇪🇹 አማርኛ")
    assert [endpoint for endpoint, _ in changed] == ["sendMessage"], changed
    assert "ቋንቋ" in changed[0][1].get("text", ""), changed[0][1]

    # The old deposit step was ended: arbitrary text no longer becomes a name.
    stale = await send_message("stale input")
    assert stale == [], stale

    # A fresh deposit starts at the first step and stores its real name.
    await start_deposit_to_name_step()
    asked_amount = await send_message("Fresh Name")
    assert [endpoint for endpoint, _ in asked_amount] == ["sendMessage"], asked_amount
    payment = await send_message("20")
    assert [endpoint for endpoint, _ in payment] == ["sendMessage"], payment
    submitted = await send_message("TXN-FRESH-1")
    assert "sendMessage" in [endpoint for endpoint, _ in submitted], submitted
    deposits = list(
        bot.db.collection("deposits").where("transactionId", "==", "TXN-FRESH-1").get()
    )
    assert deposits, "fresh deposit was not saved"
    saved = deposits[0].to_dict()
    assert saved.get("telebirrName") == "Fresh Name", saved
    assert saved.get("amount") == 20, saved
    assert saved.get("paymentMethod") == "telebirr", saved

    # 2. Inline language menu button while waiting for the deposit name.
    await start_deposit_to_name_step()
    picker = await click("menu_language")
    assert [endpoint for endpoint, _ in picker] == ["sendMessage"], picker
    assert await send_message("stale input") == []

    # 3. Inline language choice callback while waiting for the deposit name.
    await start_deposit_to_name_step()
    chosen_language = await click("language_en")
    assert [endpoint for endpoint, _ in chosen_language] == ["sendMessage"], chosen_language
    assert "Language changed" in chosen_language[0][1].get("text", ""), chosen_language[0][1]
    assert await send_message("stale input") == []

    # 4. Another top-level request (balance text) also ends the deposit flow.
    await start_deposit_to_name_step()
    balance = await send_message("balance")
    assert [endpoint for endpoint, _ in balance] == ["sendMessage"], balance
    assert await send_message("stale input") == []

    # 5. Text Cancel still responds and clears the flow.
    await start_deposit_to_name_step()
    cancelled = await send_message("Cancel")
    assert [endpoint for endpoint, _ in cancelled] == ["sendMessage"], cancelled
    assert await send_message("stale input") == []

    # 6. Switching to another conversation flow ends the previous one.
    await start_deposit_to_name_step()
    other_flow = await send_message("/register")
    assert len(other_flow) == 1, other_flow
    next_flow = await send_message("stale input")
    assert len(next_flow) == 1, next_flow
    assert next_flow[0][1].get("text") != asked_amount[0][1].get("text")

    source = (ROOT / "bot.py").read_text(encoding="utf-8")
    assert "async def _begin_fresh_request" in source
    assert "group=-1" in source


asyncio.run(run_checks())
print("Bot fresh request / language switch check: PASS")
