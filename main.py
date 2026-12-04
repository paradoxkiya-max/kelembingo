"""Wasmer Edge ASGI entrypoint.

Wasmer's Python auto-detection looks for a module-level ``app``. Importing
``wasmer_env`` first converts the injected DB_* variables into DATABASE_URL.
"""

import wasmer_env  # noqa: F401  - must run before the database module is imported

from api.admin_api import socket_app as app

__all__ = ["app"]
