"""Regression check: Telegram menu commands restart active bot conversations.

Tapping a command from Telegram's menu icon must work even while the same
bot conversation is waiting for an answer (for example, a deposit flow that
was left at the transaction-number step).
"""

import asyncio
import json
import os
import sys
import tempfile
import warnings
from datetime import datetime
from pathlib import Path

warnings.filterwarnings("ignore")

tmp = tempfile.mkdtemp(prefix="aki-conversation-restart-")
os.environ["DATABASE_URL"] = f"sqlite:///{Path(tmp) / 'restart.sqlite3'}"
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
        calls.append((endpoint, dict(data)))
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
        return [endpoint for endpoint, _ in calls if endpoint != "answerCallbackQuery"]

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
        return [endpoint for endpoint, _ in calls if endpoint != "answerCallbackQuery"]

    assert await send_message("/deposit") == ["sendMessage"]
    assert await click("deposit_method_telebirr") == ["editMessageText"]
    assert await send_message("Test User") == ["sendMessage"]
    assert await send_message("20") == ["sendMessage"]

    # The conversation is now waiting for a transaction number. Both the
    # Telegram menu command and the inline Deposit buttons must restart it.
    assert await send_message("/deposit") == ["sendMessage"]
    assert await click("menu_deposit") == ["editMessageText"]
    assert await click("bal_deposit") == ["editMessageText"]

    # Other active conversations expose the same restart entry points.
    source = (ROOT / "bot.py").read_text(encoding="utf-8")
    for snippet in (
        'CommandHandler("deposit", handle_deposit)',
        'CommandHandler("withdraw", handle_withdraw)',
        'CommandHandler("transfer", handle_transfer)',
        'CommandHandler("bonus", handle_convert_bonus)',
        'CommandHandler("register", handle_register)',
    ):
        assert snippet in source


asyncio.run(run_checks())
print("Bot conversation menu restart check: PASS")
