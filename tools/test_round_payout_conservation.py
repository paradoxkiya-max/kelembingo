"""Money conservation across round payouts, including the crash window.

A round can be marked completed and then lose its process before the winner is
credited. Nothing in the normal game loop would ever pay it again, so the
monitor has a repair pass. This test proves:

  1. completing a winner does not pretend the payout happened,
  2. the repair credits the winner exactly once, even when re-run,
  3. the pool splits exactly 80% to the winner and 20% to the house,
  4. no money is created or destroyed across the whole round.
"""
import asyncio
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{os.path.join(tmp, 'payout.sqlite3')}"
os.environ["RENDER_API_ONLY"] = "false"
os.environ["GAME_ENGINE_ENABLED"] = "false"

from api import admin_api
from firestore_db import MockFirestoreClient, engine as db_engine
from game.round_engine import ADMIN_CUT_RATIO, DERASH_RATIO, RoundEngine

mock = MockFirestoreClient()
engine = RoundEngine(mock)
engine._generate_all_cartelas_sync()

# The repair helper resolves db/engine from the module, like the monitor does.
admin_api.db = mock
admin_api.engine = engine

STAKE = 10
CARDS = 2                      # two cartelas in play -> 20 ETB pool
POOL = STAKE * CARDS
PRIZE = POOL * DERASH_RATIO     # 16 ETB
HOUSE = POOL * ADMIN_CUT_RATIO  # 4 ETB
START = 100.0
CHARGED = START - STAKE        # every player already paid for one cartela


def seed_user(uid, wallet):
    mock.collection("users").document(str(uid)).set({
        "play_wallet": wallet,
        "active_round_ids": [],
        "is_playing": False,
    })


def wallet(uid):
    return float(mock.collection("users").document(str(uid)).get().to_dict()["play_wallet"])


def round_doc(round_id):
    return mock.collection("rounds").document(round_id).get().to_dict()


def seed_round(round_id, winner, loser, extra=None):
    """A completed round whose payout never committed."""
    mock.collection("rounds").document(round_id).set({
        "status": "completed",
        "stake": STAKE,
        "player_count": CARDS,
        "players": {
            str(winner): {"name": "Winner", "cartelas": [1]},
            str(loser): {"name": "Loser", "cartelas": [2]},
        },
        "called_numbers": [1, 2, 3, 4, 5],
        "winners": [str(winner)],
        "winner_name": "Winner",
        "prize_per_winner": PRIZE,
        "admin_profit": HOUSE,
        "completed_at": "2026-01-01T00:00:00+00:00",
        "created_at": f"2026-01-01T00:00:0{round_id[-1]}+00:00",
        **(extra or {}),
    })


# Round A: the flag was written explicitly before the crash.
seed_round("crash-a", 42, 44, {"payout_processed": False})
# Round B: older data, where the field is missing entirely.
seed_round("crash-b", 43, 45)
for uid in (42, 43, 44, 45):
    seed_user(uid, CHARGED)

# ── 1. Completing a winner must not claim it was paid ──
entry = engine.build_player_cartelas(
    {"7": {"name": "P", "cartelas": [3]}}
)["7"][0]
winning_numbers = list(engine._entry_patterns(entry)[0])
seed_user(7, START)
mock.collection("rounds").document("live").set({
    "status": "playing",
    "stake": STAKE,
    "player_count": 1,
    "players": {"7": {"name": "P", "cartelas": [3]}},
    "called_numbers": winning_numbers,
    "winners": [],
})
completion = engine._complete_sync("live", 7, 3, "test_winner", len(winning_numbers))
assert completion.get("ok"), completion
live = round_doc("live")
assert live["status"] == "completed" and live["winners"] == ["7"], live
assert live["payout_processed"] is False, "completion must leave the payout to the paying transaction"
assert live["prize_per_winner"] == STAKE * DERASH_RATIO, live

# The normal loop pays it immediately afterwards.
paid_live = engine._end_sync("live", [7])
assert not paid_live.get("error"), paid_live
assert wallet(7) == START + STAKE * DERASH_RATIO, wallet(7)

# ── 2. Startup repair pays both crashed rounds exactly once ──
paid = asyncio.run(admin_api._settle_unpaid_rounds(include_recent=True))
assert paid == 2, paid
assert wallet(42) == CHARGED + PRIZE, wallet(42)
assert wallet(43) == CHARGED + PRIZE, wallet(43)
assert wallet(44) == CHARGED and wallet(45) == CHARGED
assert round_doc("crash-a")["payout_processed"] is True
assert round_doc("crash-b")["payout_processed"] is True

# Re-running the repair, or calling end_round directly, never pays twice.
assert asyncio.run(admin_api._settle_unpaid_rounds(include_recent=True)) == 0
again = engine._end_sync("crash-a", [42])
assert not again.get("error"), again
assert again.get("prize_per_winner") == PRIZE, again
assert wallet(42) == CHARGED + PRIZE

# ── 3. Conservation: wallets + house cut equal what existed before ──
total_before = 4 * START
total_after = wallet(42) + wallet(43) + wallet(44) + wallet(45) + 2 * HOUSE
assert total_after == total_before, (total_after, total_before)

# ── 4. A no-winner round returns every stake, once ──
from settlement import refund_no_winner

seed_user(50, CHARGED)
seed_user(51, CHARGED)
mock.collection("rounds").document("dry").set({
    "status": "completed",
    "stake": STAKE,
    "players": {"50": {"cartelas": [1]}, "51": {"cartelas": [2]}},
    "winners": [],
})
refund = refund_no_winner(mock, "dry", {"50": {"cartelas": [1]}, "51": {"cartelas": [2]}}, STAKE)
assert refund.get("ok") and refund.get("amount") == 2 * STAKE, refund
assert wallet(50) == START and wallet(51) == START
second = refund_no_winner(mock, "dry", idempotency_key="retry-with-new-key")
assert second.get("status") == "already_finalized", second
assert wallet(50) == START, "a refund must never be paid twice"

db_engine.dispose()
print("round payout conservation regression check: PASS")
