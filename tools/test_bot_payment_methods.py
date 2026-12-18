from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from handlers.bot_content import (
    DEFAULTS,
    LOCALE_DEFAULTS,
    AMHARIC_DEFAULTS,
    get_bot_text,
    migrate_legacy_payment_copy,
    preload_bot_content,
)


bot = (ROOT / "bot.py").read_text(encoding="utf-8")
admin = (ROOT / "dashboard-react/client/src/pages/admin/AdminDashboard.tsx").read_text(encoding="utf-8")
gateway = (ROOT / "gateway_client.py").read_text(encoding="utf-8")
api = (ROOT / "api/admin_api.py").read_text(encoding="utf-8")

# Both copy affordances remain on deposit payment details: the native code
# block (tap to copy inside Telegram) and the one-tap inline copy button.
assert "CopyTextButton" in bot
assert "copy_text=CopyTextButton(text=str(copy_value))" in bot
assert "reply_markup=_deposit_copy_markup(copy_value, language)" in bot
assert "DEPOSIT_COPY_LABELS" in bot
for label_language in ("en", "am", "om", "so", "ti"):
    assert f'"{label_language}":' in bot[bot.index("DEPOSIT_COPY_LABELS"):bot.index("def _deposit_copy_markup")], label_language
assert "deposit_method_telebirr" in bot and "deposit_method_cbe" in bot
assert "'paymentMethod': context.user_data.get('deposit_method', 'telebirr')" in bot
assert '"paymentMethod": "payment_method"' in gateway
assert "payment_method: str = \"telebirr\"" in api
assert "'deposit_submit_failed'" in bot
assert "deposit_cbe_account_number" in admin

# Duplicate transaction/reference numbers are declined in the bot quick check
# and again by the shared atomic creator/error mapping.
assert "find_duplicate_deposit(db, txn_number)" in bot
assert "'deposit_duplicate_txn'" in bot
assert 'created.get("error") == "duplicate_txn"' in bot
assert '"duplicate_transaction"' in gateway or "duplicate_transaction" in gateway
assert "deposit-create:{normalized_transaction_id}" in (ROOT / "settlement.py").read_text(encoding="utf-8")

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
        account_name="Fanueal molla",
    )
    assert "Fanueal molla" in phone_rendered, (language, "telebirr owner name")
    assert "```\n0920825100\n```" in phone_rendered, (language, "telebirr copy block")

assert DEFAULTS["deposit_cbe_account_name"] == "Fanueal molla"
assert DEFAULTS["deposit_telebirr_account_name"] == "Fanueal molla"
assert DEFAULTS["deposit_cbe_account_number"] == "1000771335571"
assert DEFAULTS["deposit_phone"] == "0920825100"
assert "deposit_cbe_account_number" not in AMHARIC_DEFAULTS
assert "deposit_cbe_account_number" not in LOCALE_DEFAULTS["om"]

# Saved old seed documents are migrated on startup instead of overriding the
# new native copy blocks indefinitely.
class _FakeDoc:
    def __init__(self, doc_id, data):
        self.id = doc_id
        self._data = data

    def to_dict(self):
        return dict(self._data)


class _FakeDocRef:
    def __init__(self, store, doc_id):
        self.store = store
        self.doc_id = doc_id

    def set(self, data, merge=False):
        if merge:
            self.store.setdefault(self.doc_id, {}).update(data)
        else:
            self.store[self.doc_id] = dict(data)


class _FakeCollection:
    def __init__(self, store):
        self.store = store

    def get(self):
        return [_FakeDoc(doc_id, data) for doc_id, data in self.store.items()]

    def document(self, doc_id):
        return _FakeDocRef(self.store, doc_id)


class _FakeDB:
    def __init__(self, bot_content):
        self.bot_content = bot_content

    def collection(self, name):
        assert name == "bot_content"
        return _FakeCollection(self.bot_content)

legacy_cbe = DEFAULTS["deposit_send_cbe"].replace(
    "Account number:\n```\n{account_number}\n```",
    "Account number: `{account_number}`",
)
legacy_phone = DEFAULTS["deposit_send_to"].replace(
    "Phone:\n```\n{phone}\n```",
    "📞 *{phone}*",
)
legacy_amharic = AMHARIC_DEFAULTS["deposit_send_cbe"].replace(
    "የሂሳብ ቁጥር:\n```\n{account_number}\n```",
    "የሂሳብ ቁጥር: `{account_number}`",
)
saved = {
    "deposit_send_cbe": {"key": "deposit_send_cbe", "content": legacy_cbe},
    "deposit_send_to": {"key": "deposit_send_to", "content": legacy_phone},
    "deposit_send_cbe__am": {"key": "deposit_send_cbe__am", "content": legacy_amharic},
    "deposit_choose_method": {"key": "deposit_choose_method", "content": "Keep my custom text"},
    "deposit_send_to__om": {
        "key": "deposit_send_to__om",
        "content": LOCALE_DEFAULTS["om"]["deposit_send_to"].replace(
            "👤 Maqaa herregaa: *{account_name}*\n", ""
        ),
    },
}
fake_db = _FakeDB(saved)
assert migrate_legacy_payment_copy(fake_db) == 4
assert saved["deposit_send_cbe"]["content"] == DEFAULTS["deposit_send_cbe"]
assert saved["deposit_send_to"]["content"] == DEFAULTS["deposit_send_to"]
assert saved["deposit_send_cbe__am"]["content"] == AMHARIC_DEFAULTS["deposit_send_cbe"]
assert saved["deposit_choose_method"]["content"] == "Keep my custom text"
assert migrate_legacy_payment_copy(fake_db) == 0
assert preload_bot_content(_FakeDB({})) == 0

print("PASS: localized TeleBirr/CBE payment methods and copyable account details")
