from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
bot = (ROOT / "bot.py").read_text(encoding="utf-8")

assert 'REQUIRED_CHANNEL = "@akibingo"' in bot
assert 'REQUIRED_CHANNEL_URL = "https://t.me/akibingo"' in bot
assert "get_chat_member(chat_id=REQUIRED_CHANNEL, user_id=user_id)" in bot
assert 'context.user_data["subscription_start_args"] = start_args' in bot
assert 'status = await _required_channel_status(context.bot, update.effective_user.id)' in bot
assert bot.index("status = await _required_channel_status(context.bot, update.effective_user.id)") < bot.index(
    "await _send_start_welcome(update, context, start_args)"
)
assert "async def subscription_verify(" in bot
assert "async def subscription_why(" in bot
assert "async def subscription_back(" in bot
assert 'pattern="^subscription_verify$"' in bot
assert 'pattern="^subscription_why$"' in bot
assert 'pattern="^subscription_back$"' in bot
for item in (
    "Security & Verification:",
    "Better Service:",
    "Communication:",
    "Community:",
    "Joining is free and takes just 10 seconds!",
):
    assert item in bot

print("Telegram required-channel subscription gate check: PASS")
