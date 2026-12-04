"""Telegram webhook delivery for stateless Wasmer Edge instances.

Instead of long-polling (which needs a permanent process and gives Telegram
409 conflicts when more than one instance runs), Telegram POSTs each update to
``POST /telegram/{bot_name}``. The corresponding python-telegram-bot
Application processes that single update and can reply through the Bot API.
"""

import asyncio
import hmac
import logging
import os
from typing import Callable, Dict

from fastapi import APIRouter, HTTPException, Request
from telegram import Update

logger = logging.getLogger(__name__)

router = APIRouter()

_BOT_SPECS = {
    "game": ("BOT_TOKEN", "bot"),
    "admin": ("ADMIN_BOT_TOKEN", "admin_bot"),
    "support": ("SUPPORT_BOT_TOKEN", "support_bot"),
    "admin_support": ("ADMIN_SUPPORT_BOT_TOKEN", "admin_support_bot"),
    "admin_talk": ("ADMIN_TALK_BOT_TOKEN", "admin_talk_bot"),
}

_builders: Dict[str, Callable] = {}
_applications: Dict[str, object] = {}
_init_lock = asyncio.Lock()


def _configured(name: str) -> bool:
    value = os.getenv(name, "").strip()
    return bool(value) and not value.lower().startswith(("your_", "placeholder", "replace_"))


def _register_builders() -> None:
    if _builders:
        return
    for bot_name, (env_name, module_name) in _BOT_SPECS.items():
        if not _configured(env_name):
            continue
        try:
            module = __import__(module_name)
            _builders[bot_name] = module.create_application
            logger.info("Registered Telegram webhook bot: %s", bot_name)
        except Exception as exc:  # pragma: no cover - defensive for optional bots
            logger.warning("Could not register webhook bot %s: %s", bot_name, exc)


async def _get_application(bot_name: str):
    _register_builders()
    if bot_name not in _builders:
        raise HTTPException(status_code=404, detail="unknown bot")

    async with _init_lock:
        if bot_name not in _applications:
            app = _builders[bot_name]()
            if app is None:
                raise HTTPException(status_code=503, detail="bot is not configured")
            await app.initialize()
            await app.start()
            _applications[bot_name] = app
            logger.info("Initialised Telegram Application for webhook bot: %s", bot_name)
    return _applications[bot_name]


@router.post("/telegram/{bot_name}")
async def telegram_webhook(bot_name: str, request: Request):
    """Receive a Telegram update and hand it to the matching bot Application."""
    secret = os.getenv("TELEGRAM_WEBHOOK_SECRET", "").strip()
    if secret:
        provided = request.headers.get("x-telegram-bot-api-secret-token", "")
        if not hmac.compare_digest(provided, secret):
            raise HTTPException(status_code=403, detail="invalid secret token")

    try:
        data = await request.json()
    except Exception as exc:  # pragma: no cover - malformed request
        raise HTTPException(status_code=400, detail="invalid JSON") from exc

    app = await _get_application(bot_name)
    update = Update.de_json(data, app.bot)
    if update is None:
        return {"ok": True}

    await app.process_update(update)
    return {"ok": True}
