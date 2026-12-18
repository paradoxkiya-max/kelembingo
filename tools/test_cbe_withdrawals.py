from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from handlers.bot_content import DEFAULTS, LOCALE_DEFAULTS, AMHARIC_DEFAULTS, get_bot_text


def read(relative):
    return (ROOT / relative).read_text(encoding="utf-8")


bot = read("bot.py")
api = read("api/admin_api.py")
admin_bot = read("admin_bot.py")
gateway = read("gateway_client.py")
settlement = read("settlement.py")
wallet = read("dashboard-react/client/src/pages/Wallet.tsx")
admin_dashboard = read("dashboard-react/client/src/pages/admin/AdminDashboard.tsx")
gateway_ts = read("dashboard-react/client/src/lib/gateway.ts")
prefs = read("dashboard-react/client/src/lib/playerPreferences.ts")

# Bot withdrawal flow offers TeleBirr and CBE and captures the player's own
# CBE account holder name and account number.
assert "withdraw_method_telebirr" in bot
assert "withdraw_method_cbe" in bot
assert "WITHDRAW_METHOD, WITHDRAW_CBE_NAME, WITHDRAW_CBE_ACCOUNT" in bot
assert "'withdraw_method'" in bot
assert "'withdraw_cbe_account_number'" in bot
assert "'paymentMethod': payment_method" in bot
assert "withdrawal_data['cbeAccountNumber'] = cbe_account_number" in bot
assert "withdraw_cbe_submitted" in bot
assert "withdraw_approved_cbe" in bot
assert "admin_withdrawal_notification_cbe" in bot
assert "_withdraw_method_keyboard" in bot

# All five languages have withdrawal method / CBE copy.
required = (
    "withdraw_choose_method",
    "withdraw_ask_name",
    "withdraw_cbe_ask_name",
    "withdraw_cbe_ask_account",
    "withdraw_cbe_invalid_account",
    "withdraw_cbe_submitted",
    "withdraw_approved_cbe",
    "admin_withdrawal_notification_cbe",
)
for language in ("en", "am", "om", "so", "ti"):
    for key in required:
        assert get_bot_text(key, language=language), (language, key)
    rendered = get_bot_text(
        "withdraw_cbe_submitted",
        language=language,
        amount=50,
        telebirr_name="Player Name",
        cbe_account_number="1000123456789",
        withdrawal_id="w-1",
    )
    assert "50" in rendered and "Player Name" in rendered and "1000123456789" in rendered
    admin_rendered = get_bot_text(
        "admin_withdrawal_notification_cbe",
        language=language,
        first_name="Player",
        username="player",
        telebirr_name="Player Name",
        cbe_account_number="1000123456789",
        amount=50,
        phone="0911000000",
        withdrawal_id="w-1",
        timestamp="now",
    )
    assert "Player Name" in admin_rendered and "1000123456789" in admin_rendered

assert "withdraw_choose_method" in DEFAULTS
assert "withdraw_cbe_submitted" in AMHARIC_DEFAULTS
assert "withdraw_cbe_submitted" in LOCALE_DEFAULTS["om"]
assert "withdraw_cbe_submitted" in LOCALE_DEFAULTS["so"]
assert "withdraw_cbe_submitted" in LOCALE_DEFAULTS["ti"]

# Backend accepts CBE withdrawal payloads, validates method-specific fields,
# persists them and stores/returns method metadata for notifications.
for marker in (
    "payment_method: str = \"telebirr\"",
    "cbe_account_number: str = \"\"",
    "def _normalize_withdrawal_method",
    "def _normalize_cbe_account",
    "def _valid_cbe_account",
    "invalid_cbe_account",
    "invalid_payment_method",
    "'paymentMethod': payment_method",
    "withdrawal_data['cbeAccountNumber'] = cbe_account",
    "admin_withdrawal_notification_cbe",
):
    assert marker in api, marker
assert "cbeAccountNumber" in admin_bot and "admin_withdrawal_notification_cbe" in admin_bot
assert "withdraw_approved_cbe" in admin_bot
assert '"cbeAccountNumber": "cbe_account_number"' in gateway
assert '"payment_method": payment_method' in settlement
assert '"cbe_account_number": data.get("cbeAccountNumber")' in settlement

# Web wallet lets players choose TeleBirr or CBE and submit the CBE fields.
for marker in (
    'method: "telebirr" | "cbe"',
    "withdraw-method-${method}",
    "withdraw-cbe-name",
    "withdraw-cbe-account",
    "payment_method: \"cbe\" as const",
    "cbe_account_number: cbeAccount",
    "cbeAccountNumberRequired",
):
    assert marker in wallet, marker
assert "payment_method?: \"telebirr\" | \"cbe\"" in gateway_ts
assert "cbe_account_number" in gateway_ts
for key in (
    "withdrawSubtitle",
    "paymentMethod",
    "cbeLabel",
    "cbeAccountName",
    "cbeAccountNumber",
    "cbeAccountNameRequired",
    "cbeAccountNumberRequired",
):
    assert prefs.count(f"{key}:") >= 5, key
assert "paymentMethod || item.payment_method" in admin_dashboard
assert "cbeAccountNumber || item.cbe_account_number" in admin_dashboard

print("PASS: CBE withdrawal flow, localization, API, notifications and UI")
