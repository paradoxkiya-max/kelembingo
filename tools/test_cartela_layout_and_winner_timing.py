"""Behavioural regression: cartela layout contract + winner timing.

The old string-only contracts could not catch a card-layout change. This test
exercises the real engine:

  1. every stored cartela carries the active layout version/fingerprint,
  2. a stale stored layout is detected and fully regenerated (never mixed),
  3. a card's own pattern always wins once its numbers are called,
  4. a full round produces a winner on or before the nominal call cap,
  5. a stored target_winner that is unreachable on the current cards is
     re-derived instead of chasing numbers that can never complete a line.
"""
import asyncio
import os
import random
import tempfile
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.pop("RENDER_API_ONLY", None)

with tempfile.TemporaryDirectory() as tmp:
    os.environ["DATABASE_URL"] = f"sqlite:///{Path(tmp) / 'cartela-layout.sqlite3'}"

    from firestore_db import MockFirestoreClient
    from game import round_engine
    from game.round_engine import (
        RoundEngine,
        CARTELA_LAYOUT_VERSION,
        CARTELA_GENERATOR_SIGNATURE,
        GAME_LENGTH_RANGE,
    )

    assert CARTELA_LAYOUT_VERSION >= 2, CARTELA_LAYOUT_VERSION
    assert CARTELA_GENERATOR_SIGNATURE.startswith(f"cartela-v{CARTELA_LAYOUT_VERSION}-")

    db = MockFirestoreClient()
    engine = RoundEngine(db)

    # ── 1. Generation writes the layout contract ──
    first = engine._generate_all_cartelas_sync()
    assert first["status"] == "generated", first
    assert first["count"] == 500, first
    docs = list(db.collection("cartelas_master").get())
    assert len(docs) == 500, len(docs)
    for doc in docs:
        data = doc.to_dict()
        assert data.get("layout_version") == CARTELA_LAYOUT_VERSION, doc.id
        assert data.get("generator_signature") == CARTELA_GENERATOR_SIGNATURE, doc.id
        assert len(data.get("cartela") or []) == 25, doc.id

    # Re-running is a no-op while the layout is current.
    second = engine._generate_all_cartelas_sync()
    assert second["status"] == "already_exists", second
    assert engine.layout_status()["status"] == "current"

    # ── 2. A stale layout is regenerated, never mixed ──
    stale_doc = db.collection("cartelas_master").document("1")
    stale_payload = stale_doc.get().to_dict()
    stale_payload["layout_version"] = 1
    stale_payload["generator_signature"] = "cartela-v1-legacy"
    stale_payload["cartela"] = list(range(1, 26))  # placeholder "1 2 3 4 5" board
    stale_doc.set(stale_payload)
    assert engine.layout_status()["status"] == "stale"

    rebuilt = engine._generate_all_cartelas_sync()
    assert rebuilt["status"] == "regenerated", rebuilt
    assert rebuilt["count"] == 500, rebuilt
    fresh = db.collection("cartelas_master").document("1").get().to_dict()
    assert fresh["layout_version"] == CARTELA_LAYOUT_VERSION
    assert fresh["generator_signature"] == CARTELA_GENERATOR_SIGNATURE
    assert fresh["cartela"] != list(range(1, 26)), "stale card survived regeneration"
    assert engine.layout_status()["status"] == "current"

    # ── 3. Every card's own patterns win when their numbers are called ──
    for doc in docs:
        flat = doc.to_dict()["cartela"]
        patterns = engine.get_cartela_patterns(flat)
        for pattern in patterns:
            assert engine._has_winner([pattern], set(pattern)) is True, (doc.id, pattern)
        # Nothing wins before any number is called.
        assert engine._has_winner(patterns, set()) is False, doc.id

    # ── 4. Real rounds always finish with a winner inside the cap ──
    rng = random.Random(20261216)
    players_pool = [str(n) for n in range(1, 9)]
    for round_no in range(4):
        round_id = f"layout-round-{round_no}"
        players = {}
        for uid in players_pool:
            players[uid] = {
                "name": f"Player {uid}",
                "cartelas": rng.sample(range(1, 501), 2),
                "joined_at": f"2026-01-01T00:00:0{uid}+00:00",
            }
        db.collection("rounds").document(round_id).set({
            "status": "playing",
            "stake": 10,
            "players": players,
            "player_count": len(players),
            "called_numbers": [],
            "winners": [],
            "payout_processed": False,
            "game_target": rng.randint(*GAME_LENGTH_RANGE),
        })

        winner_call = None
        for _ in range(GAME_LENGTH_RANGE[1] + 5):
            number = asyncio.run(engine.call_number(round_id))
            assert isinstance(number, int), (round_id, number)
            data = db.collection("rounds").document(round_id).get().to_dict()
            called = data.get("called_numbers") or []
            cartelas = asyncio.run(asyncio.to_thread(engine.build_player_cartelas, players))
            winners = asyncio.run(asyncio.to_thread(engine.evaluate_winners, cartelas, called))
            if winners:
                winner_call = len(called)
                winner_id = winners[0]["user_id"]
                winning_card = winners[0]["cartela_number"]
                card = next(
                    entry for entry in cartelas[winner_id]
                    if entry["cartela_number"] == winning_card
                )
                assert engine._has_winner(engine._entry_patterns(card), set(called)), (
                    round_id, winner_id, winning_card, called,
                )
                break

        assert winner_call is not None, f"{round_id}: no winner inside the call budget"
        assert winner_call <= GAME_LENGTH_RANGE[1], (round_id, winner_call)
        assert len(data["called_numbers"]) == len(set(data["called_numbers"])), round_id
        target = data.get("target_winner")
        assert isinstance(target, dict) and target.get("pattern"), (round_id, target)
        assert engine._target_winner_reachable(target, cartelas), (round_id, target)

    # ── 5. An unreachable stored target is replaced, not chased ──
    round_id = "layout-stale-target"
    players = {"1": {"name": "Player 1", "cartelas": [1, 2], "joined_at": "2026-01-01T00:00:00+00:00"}}
    db.collection("rounds").document(round_id).set({
        "status": "playing",
        "stake": 10,
        "players": players,
        "player_count": 1,
        "called_numbers": [],
        "winners": [],
        "payout_processed": False,
        "game_target": 20,
        "target_winner": {"user_id": "1", "cartela_number": 1, "pattern": [76, 77, 78]},
    })
    asyncio.run(engine.call_number(round_id))
    stored = db.collection("rounds").document(round_id).get().to_dict()
    replaced = stored.get("target_winner") or {}
    assert replaced.get("pattern") != [76, 77, 78], replaced
    cartelas = asyncio.run(asyncio.to_thread(engine.build_player_cartelas, players))
    assert engine._target_winner_reachable(replaced, cartelas), replaced

print("cartela layout + winner timing regression check: PASS")
