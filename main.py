"""Wasmer Edge ASGI entrypoint.

Wasmer's Python auto-detection looks for a module-level ``app``. Importing
``wasmer_env`` first converts the injected DB_* variables into DATABASE_URL.
"""

import wasmer_env  # noqa: F401 - must run before the database module is imported

from api.admin_api import app as fastapi_app, socket_app
from telegram_webhook import install_telegram_webhook

install_telegram_webhook(fastapi_app)

# Keep Socket.IO and FastAPI mounted together while adding Telegram's webhook
# route to the inner FastAPI application.
app = socket_app

__all__ = ["app"]
