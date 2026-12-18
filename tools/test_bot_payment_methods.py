from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from handlers.bot_content import DEFAULTS, LOCALE_DEFAULTS, AMHARIC_DEFAULTS, get_bot_text


bot = (ROOT / "bot.py").read_text(encoding="utf-8")
admin = (ROOT / "dashboard-react/client/src/pages/admin/AdminDashboard.tsx").read_text(encoding="utf-8")
gateway = (ROOT / "gateway_client.py").read_text(encoding="utf-8")
api = (ROOT / "api/admin_api.py").read_text(encoding="utf-8")

assert "CopyTextButton" not in bot
assert "copy_markup" not in bot
assert "deposit_method_telebirr" in bot and "deposit_method_cbe" in bot
assert "'paymentMethod': context.user_data.get('deposit_method', 'telebirr')" in bot
assert '"paymentMethod": "payment_method"' in gateway
assert "payment_method: str = \"telebirr\"" in api
assert "'deposit_submit_failed'" in bot
assert "deposit_cbe_account_number" in admin

required = ("deposit_choose_method", "deposit_send_cbe", "deposit_cbe_unconfigured")
for language in ("en", "am", "om", "so", "ti"):
    for key in required:
        assert get_bot_text(key, language=language), (language, key)
    rendered = get_bot_text(
        "deposit_send_cbe",
        language=language,
        amount=100,
        account_name="Aki Bingo",
        account_number="1234567890",
        branch="Addis Ababa",
        account_type="Business",
    )
    assert "1234567890" in rendered and "100" in rendered
    assert "```\n1234567890\n```" in rendered, (language, "cbe copy block")
    phone_rendered = get_bot_text(
        "deposit_send_to",
        language=language,
        amount=100,
        phone="0920825100",
    )
    assert "```\n0920825100\n```" in phone_rendered, (language, "telebirr copy block")

assert DEFAULTS["deposit_cbe_account_name"] == "Fanueal molla"
assert DEFAULTS["deposit_cbe_account_number"] == "1000771335571"
assert DEFAULTS["deposit_phone"] == "0920825100"
assert "deposit_cbe_account_number" not in AMHARIC_DEFAULTS
assert "deposit_cbe_account_number" not in LOCALE_DEFAULTS["om"]

print("PASS: localized TeleBirr/CBE payment methods and copyable account details")
