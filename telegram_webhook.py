"""Telegram webhook delivery for stateless Wasmer Edge instances.

Telegram sends updates to ``POST /telegram/{bot_name}``. The Wasmer API
registers the main game bot's webhook at startup when
``TELEGRAM_WEBHOOK_BASE_URL`` is configured. Long polling is not used here.
"""

import asyncio
import hashlib
import hmac
import logging
import os
import re
from typing import Callable, Dict, Optional, Tuple
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from telegram import Bot, Update
from telegram_menu import configure_game_bot_menu

logger = logging.getLogger(__name__)
# Telegram embeds bot tokens in API request URLs; httpx logs those URLs at INFO.
logging.getLogger("httpx").setLevel(logging.WARNING)
router = APIRouter()

_BOT_SPECS: Dict[str, Tuple[str, str]] = {
    "game": ("BOT_TOKEN", "bot"),
    "admin": ("ADMIN_BOT_TOKEN", "admin_bot"),
    "support": ("SUPPORT_BOT_TOKEN", "support_bot"),
    "admin_support": ("ADMIN_SUPPORT_BOT_TOKEN", "admin_support_bot"),
    "admin_talk": ("ADMIN_TALK_BOT_TOKEN", "admin_talk_bot"),
}
_SECRET_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{1,256}$")
_builders: Dict[str, Callable] = {}
_applications: Dict[str, object] = {}
_init_lock = asyncio.Lock()


def _configured_token(env_name: str) -> Optional[str]:
    """Return a real configured token, not a Blueprint placeholder."""
    value = os.getenv(env_name, "").strip()
    if not value or value.lower().startswith(("your_", "placeholder", "replace_")):
        return None
    return value


def _webhook_secret(bot_name: str, token: str) -> str:
    """Return Telegram's per-bot secret header value without logging it."""
    configured = os.getenv("TELEGRAM_WEBHOOK_SECRET", "").strip()
    if configured:
        if not _SECRET_TOKEN_RE.fullmatch(configured):
            raise ValueError("TELEGRAM_WEBHOOK_SECRET has invalid characters or length")
        return configured

    # A stable secret derived from the bot token avoids requiring another
    # Wasmer secret while keeping the webhook header authenticated by default.
    message = f"kelembingo-telegram-webhook:{bot_name}".encode("utf-8")
    return hmac.new(token.encode("utf-8"), message, hashlib.sha256).hexdigest()


def _register_builders() -> None:
    if _builders:
        return
    for bot_name, (env_name, module_name) in _BOT_SPECS.items():
        if not _configured_token(env_name):
            continue
        try:
            module = __import__(module_name)
            _builders[bot_name] = module.create_application
            logger.info("Registered Telegram webhook bot: %s", bot_name)
        except Exception as exc:  # pragma: no cover - optional bots may be incomplete
            logger.warning("Could not register webhook bot %s (%s)", bot_name, type(exc).__name__)


async def _register_bot_webhook(bot_name: str, token: str, base_url: str) -> bool:
    """Register one configured bot without exposing its token in logs."""
    try:
        secret_token = _webhook_secret(bot_name, token)
    except ValueError as exc:
        logger.error("Telegram webhook registration skipped for bot=%s (%s).", bot_name, type(exc).__name__)
        return False

    bot = Bot(token=token)
    initialized = False
    try:
        await bot.initialize()
        initialized = True
        if bot_name == "game":
            await configure_game_bot_menu(bot)
        await bot.set_webhook(
            url=f"{base_url}/telegram/{bot_name}",
            secret_token=secret_token,
            allowed_updates=Update.ALL_TYPES,
            drop_pending_updates=False,
        )
        logger.info("Registered Telegram webhook bot=%s at /telegram/%s.", bot_name, bot_name)
        return True
    except Exception as exc:
        # Avoid logging exception text: Bot API errors can include the tokenized API URL.
        logger.error("Could not register Telegram webhook for bot=%s (%s).", bot_name, type(exc).__name__)
        return False
    finally:
        if initialized:
            try:
                await bot.shutdown()
            except Exception as exc:  # pragma: no cover - defensive cleanup
                logger.warning("Telegram webhook cleanup failed for bot=%s (%s).", bot_name, type(exc).__name__)


async def register_configured_bot_webhooks() -> int:
    """Register webhooks for all distinct bot tokens configured on Wasmer."""
    configured = []
    seen_tokens: Dict[str, str] = {}
    for bot_name, (env_name, _) in _BOT_SPECS.items():
        token = _configured_token(env_name)
        if not token:
            continue
        previous_bot = seen_tokens.get(token)
        if previous_bot:
            logger.error(
                "Skipping Telegram webhook bot=%s: configured token duplicates bot=%s.",
                bot_name,
                previous_bot,
            )
            continue
        seen_tokens[token] = bot_name
        configured.append((bot_name, token))

    if not configured:
        logger.info("Telegram webhook registration skipped: no bot tokens are configured.")
        return 0

    base_url = os.getenv("TELEGRAM_WEBHOOK_BASE_URL", "").strip().rstrip("/")
    parsed = urlsplit(base_url)
    if (
        parsed.scheme != "https"
        or not parsed.netloc
        or parsed.path not in ("", "/")
        or parsed.query
        or parsed.fragment
    ):
        logger.warning("Telegram webhook registration skipped: TELEGRAM_WEBHOOK_BASE_URL must be an HTTPS base URL.")
        return 0

    registered = 0
    for bot_name, token in configured:
        if await _register_bot_webhook(bot_name, token, base_url):
            registered += 1
    logger.info("Telegram webhook startup complete: %d/%d configured bot(s) registered.", registered, len(configured))
    return registered


def install_telegram_webhook(fastapi_app) -> None:
    """Mount update endpoints and register configured bot webhooks on startup."""
    if getattr(fastapi_app, "_kelembingo_webhook_installed", False):
        return
    fastapi_app.include_router(router)
    fastapi_app.on_event("startup")(register_configured_bot_webhooks)
    fastapi_app._kelembingo_webhook_installed = True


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
    """Authenticate, receive, and process one Telegram update."""
    spec = _BOT_SPECS.get(bot_name)
    if spec is None:
        raise HTTPException(status_code=404, detail="unknown bot")
    token = _configured_token(spec[0])
    if not token:
        raise HTTPException(status_code=404, detail="unknown bot")

    try:
        expected_secret = _webhook_secret(bot_name, token)
    except ValueError as exc:
        raise HTTPException(status_code=503, detail="webhook secret is misconfigured") from exc

    provided_secret = request.headers.get("x-telegram-bot-api-secret-token", "")
    if not hmac.compare_digest(provided_secret.encode("utf-8"), expected_secret.encode("ascii")):
        raise HTTPException(status_code=403, detail="invalid secret token")

    try:
        data = await request.json()
    except Exception as exc:  # pragma: no cover - malformed request
        raise HTTPException(status_code=400, detail="invalid JSON") from exc

    app = await _get_application(bot_name)
    update = Update.de_json(data, app.bot)
    if update is not None:
        await app.process_update(update)
    return {"ok": True}
