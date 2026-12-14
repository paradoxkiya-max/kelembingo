"""Regression checks for Telegram webhook delivery on Wasmer Edge."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
webhook_source = (ROOT / "telegram_webhook.py").read_text()
menu_source = (ROOT / "telegram_menu.py").read_text()
main_source = (ROOT / "main.py").read_text()
gateway_source = (ROOT / "run_gateway.py").read_text()
wasmer_requirements = (ROOT / "requirements-wasmer.txt").read_text()

assert '"/telegram/{bot_name}"' in webhook_source
assert 'os.getenv("TELEGRAM_WEBHOOK_BASE_URL"' in webhook_source
assert 'await bot.set_webhook(' in webhook_source
assert 'await configure_game_bot_menu(bot)' in webhook_source
assert 'if bot_name == "game":' in webhook_source
assert 'await bot.set_my_commands(list(GAME_BOT_COMMANDS))' in menu_source
assert 'await bot.set_chat_menu_button(menu_button=MenuButtonCommands())' in menu_source
assert 'url=f"{base_url}/telegram/{bot_name}"' in webhook_source
assert 'secret_token=secret_token' in webhook_source
assert 'drop_pending_updates=False' in webhook_source
assert 'hmac.compare_digest(' in webhook_source
assert 'x-telegram-bot-api-secret-token' in webhook_source
assert 'for bot_name, (env_name, _) in _BOT_SPECS.items():' in webhook_source
assert 'fastapi_app.on_event("startup")(register_configured_bot_webhooks)' in webhook_source
assert 'configured token duplicates bot=%s' in webhook_source
assert 'fastapi_app.add_event_handler' not in webhook_source
assert 'logging.getLogger("httpx").setLevel(logging.WARNING)' in webhook_source
assert "install_telegram_webhook(fastapi_app)" in main_source
assert "install_telegram_webhook(fastapi_app)" in gateway_source
assert "python-telegram-bot" in wasmer_requirements

print("Wasmer Telegram webhook contract check: PASS")
