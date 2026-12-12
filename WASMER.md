# Wasmer Edge deployment

This branch deploys the stateless API gateway to Wasmer Edge and supports
Telegram webhook delivery for the main game bot.

## What runs where

| Component | Host | Notes |
|---|---|---|
| FastAPI + Socket.IO gateway (`api/admin_api.py`) | Wasmer Edge | Stateless, auto-scaled, managed Postgres |
| Main game bot | Wasmer Edge | Receives updates at `/telegram/game`; no long-polling worker is started |
| Other Telegram bots | Webhook or persistent worker host | The API-only entrypoint does not start their polling workers |
| React frontend (`dashboard-react/`) | Wasmer Edge static site | Built with Vite, served from `dist/public` |

The app's round loop (`GAME_ENGINE_ENABLED`) is **disabled by default on
Wasmer** because its task map lives in process memory and cannot be shared by
multiple ephemeral instances. Keep a single external worker for round
progression, or accept that live rounds only work while the gateway is pinned
to one instance.

## Files added

- `main.py` â€” ASGI entrypoint exposing `app` for Wasmer's Python detector.
- `wasmer_api.py` â€” explicit Uvicorn runner for local testing.
- `wasmer_env.py` â€” converts Wasmer's `DB_*` variables into `DATABASE_URL` and
  applies safe stateless defaults. Imported before `firestore_db`.
- `telegram_webhook.py` â€” registers the main bot webhook and validates
  Telegram secret-token headers.
- `requirements-wasmer.txt` â€” WASIX-friendly dependencies (pg8000 instead of
  psycopg2, no OCR/TTS tooling).
- `app.yaml` â€” backend app config with managed Postgres.

## Backend steps

1. Install the CLI and log in:
   ```powershell
   iwr win.wasmer.io -useb | iex
   wasmer login
   ```
2. Ensure the deployed `requirements.txt` includes the Wasmer-compatible
   dependencies, including `python-telegram-bot` for webhook handling.
3. Build the frontend first (see below) so you know the public URL, then
   deploy:
   ```bash
   wasmer deploy
   ```
4. Set app secrets (never commit these):
   ```bash
   wasmer app secrets create BOT_TOKEN
   wasmer app secrets create ADMIN_BOT_TOKEN
   wasmer app secrets create ADMIN_CHAT_ID
   wasmer app secrets create ADMIN_USERNAME
   wasmer app secrets create ADMIN_PASSWORD
   wasmer app secrets create ADMIN_AUTH_SECRET
   wasmer app secrets create INTERNAL_API_KEY
   ```
5. Set `TELEGRAM_WEBHOOK_BASE_URL` to the public HTTPS base URL of the backend
   app, without a path, query, or fragment. On startup, the API registers the
   main bot at `<base-url>/telegram/game`. The route validates Telegram's
   secret-token header; if `TELEGRAM_WEBHOOK_SECRET` is not set, a stable
   per-bot value is derived from the bot token automatically. Do not run
   long-polling for this bot token while its webhook is active.

   Managed Postgres credentials are injected automatically as `DB_HOST`,
   `DB_PORT`, `DB_NAME`, `DB_USERNAME`, `DB_PASSWORD` and converted by
   `wasmer_env.py`.

## Frontend steps

From `dashboard-react/`:

```bash
pnpm install --frozen-lockfile
VITE_GATEWAY_URL=https://<your-api>.wasmer.app pnpm build
```

`Staticfile` points the static server at `dist/public`, and
`settings/config.toml` enables `page-fallback = "/index.html"` so direct
routes like `/admin` and `/history` work.

Then:

```bash
wasmer deploy
```

`gateway.ts` now falls back to the browser origin when `VITE_GATEWAY_URL` is
absent; setting it explicitly is still recommended because the API is on a
different `*.wasmer.app` domain.

## Known limitations

- Wasmer Edge's persistent workloads are still listed as in-development in the
  official docs. The main game bot uses a webhook; the API-only entrypoint does
  not start polling workers for the other bots.
- Socket.IO room state is per-instance. Pin the app to one region and expect
  reconnect behaviour when instances are replaced.
- `pytesseract` / `gTTS` are only used by scripts under `tools/` and are not
  part of the runtime gateway.
- For zero-downtime data, keep using the managed Postgres database; do not
  rely on local SQLite or Edge volumes for the primary database.

> Frontend rebuild: VITE_GATEWAY_URL must be enabled for Build so the Mini App and admin login reach the backend.
