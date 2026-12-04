"""Explicit Uvicorn runner for local testing of the Wasmer gateway layout.

    python wasmer_api.py

On Wasmer Edge the platform normally imports ``main:app`` directly; this file
is provided for manual running and for setups that prefer an explicit command.
"""

import os

import wasmer_env  # noqa: F401  - must run before the database module is imported

import uvicorn


def main() -> None:
    from api.admin_api import socket_app

    port = int(os.getenv("PORT", "80"))
    uvicorn.run(socket_app, host="0.0.0.0", port=port)


if __name__ == "__main__":
    main()
