"""Behavioural regression: cartela layout contract + winner timing.

The old string-only contracts could not catch a card-layout change. This test
exercises the real engine:

  1. every stored cartela carries the active layout version/fingerprint,
  2. a stale stored layout is detected and fully regenerated (never mixed),
  3. a card's own pattern always wins once its numbers are called,
  4. a full round produces a winner on or before the nominal call cap,
  5. a stored target_winner that is unreachable on the current cards is
     re-derived instead of chasing numbers that can never complete a line,
  6. an empty or partial master pool never disables the engine: the canonical
     generator keeps every card resolvable (the production failure),
  7. a stake reserved for a selection that never became a join is refunded.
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

with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
    os.environ["DATABASE_URL"] = f"sqlite:///{Path(tmp) / 'cartela-layout.sqlite3'}"

    from firestore_db import MockFirestoreClient, engine as db_engine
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

    def assert_family_run_limit(calls):
        families = [(int(number) - 1) // 15 for number in calls]
        for index in range(2, len(families)):
            assert not (
                families[index] == families[index - 1] == families[index - 2]
            ), calls

    assert engine._would_exceed_family_run([31, 38], 44) is True
    assert engine._would_exceed_family_run([31, 50], 38) is False
    assert engine._family_spacer_budget([31, 32, 33, 34, 35]) == 2
    assert engine._family_spacer_budget([31, 32, 33, 34]) == 1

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
            assert_family_run_limit(called)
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

    # ── 6. An empty master pool must not disable the engine ──
    # This is the live production failure: the pool was emptied, the picker fell
    # back to client-generated cards, and the engine had nothing to validate, so
    # no round could ever end with a winner.
    for doc in list(db.collection("cartelas_master").get()):
        db.collection("cartelas_master").document(doc.id).delete()
    engine._invalidate_cartela_caches()
    assert engine.layout_status()["status"] == "missing", engine.layout_status()

    canonical = asyncio.run(engine.get_cartela(12))
    assert canonical["cartela"] == round_engine._generate_cartela_flat(12 * 1337), canonical
    assert canonical["layout_ok"] is True, canonical
    published = asyncio.run(engine.get_all_cartelas())
    assert len(published) == 500, len(published)

    empty_pool_round = "layout-empty-pool"
    empty_players = {
        str(uid): {
            "name": f"Player {uid}",
            "cartelas": [uid, uid + 20],
            "joined_at": f"2026-01-01T00:00:{uid:02d}+00:00",
        }
        for uid in range(1, 5)
    }
    db.collection("rounds").document(empty_pool_round).set({
        "status": "playing",
        "stake": 10,
        "players": empty_players,
        "player_count": len(empty_players),
        "called_numbers": [],
        "winners": [],
        "payout_processed": False,
        "game_target": 20,
    })
    empty_pool_winner_at = None
    for _ in range(GAME_LENGTH_RANGE[1] + 5):
        number = asyncio.run(engine.call_number(empty_pool_round))
        assert isinstance(number, int), number
        live = db.collection("rounds").document(empty_pool_round).get().to_dict()
        live_called = live.get("called_numbers") or []
        assert_family_run_limit(live_called)
        live_cards = asyncio.run(asyncio.to_thread(engine.build_player_cartelas, empty_players))
        if asyncio.run(asyncio.to_thread(engine.evaluate_winners, live_cards, live_called)):
            empty_pool_winner_at = len(live_called)
            break
    assert empty_pool_winner_at is not None, "empty master pool produced no winner"
    assert empty_pool_winner_at <= GAME_LENGTH_RANGE[1], empty_pool_winner_at

    # A partial set is repaired in place, never emptied.
    refreshed = engine._generate_all_cartelas_sync()
    assert refreshed["count"] == 500, refreshed
    db.collection("cartelas_master").document("250").delete()
    assert engine.layout_status()["status"] == "stale"
    repaired = engine._generate_all_cartelas_sync()
    assert repaired["status"] == "regenerated", repaired
    assert len(list(db.collection("cartelas_master").get())) == 500, "repair emptied the pool"
    assert engine.layout_status()["status"] == "current"

    # ── 7. Phase 1's precomputed state must match a brute-force scan ──
    # _call_number_sync scores candidates from per-card summaries to stay fast
    # with hundreds of cartelas. This pins those summaries to the naive
    # definition so the speed-up can never quietly change what gets called.
    from game.round_engine import BINGO_NUMBERS

    for trial in range(25):
        sample_players = {
            str(uid): {
                "name": f"P{uid}",
                "cartelas": random.sample(range(1, 501), random.randint(1, 2)),
                "joined_at": f"2026-01-01T00:00:{uid:02d}+00:00",
            }
            for uid in range(1, random.randint(2, 8))
        }
        engine._invalidate_cartela_caches()
        sample_cards = asyncio.run(
            asyncio.to_thread(engine.build_player_cartelas, sample_players)
        )
        called = set(random.sample(BINGO_NUMBERS, random.randint(0, 30)))
        available = [n for n in BINGO_NUMBERS if n not in called]
        state = engine._phase1_state(sample_cards, called)

        # completions must be exactly the numbers whose call creates a winner;
        # if a line is already complete, Phase 1 rejects every candidate instead.
        brute_completions = set()
        any_complete = False
        for cartelas in sample_cards.values():
            for entry in cartelas:
                if engine._has_winner(engine._entry_patterns(entry), called):
                    any_complete = True
        if any_complete:
            assert state["already_complete"] is True, trial
        else:
            for candidate in available:
                simulated = called | {candidate}
                if any(
                    engine._has_winner(engine._entry_patterns(entry), simulated)
                    for cartelas in sample_cards.values()
                    for entry in cartelas
                ):
                    brute_completions.add(candidate)
            assert state["already_complete"] is False, trial
            assert state["completions"] == brute_completions, (
                trial,
                state["completions"] ^ brute_completions,
            )

        # closest/remaining must reproduce the naive before/after progress score
        entries = [
            entry
            for cartelas in sample_cards.values()
            for entry in cartelas
            if engine._entry_patterns(entry)
        ]
        for candidate in available[:12]:
            simulated = called | {candidate}
            expected = 0
            for entry in entries:
                before = min(
                    sum(n not in called for n in pattern)
                    for pattern in engine._entry_patterns(entry)
                )
                after = min(
                    sum(n not in simulated for n in pattern)
                    for pattern in engine._entry_patterns(entry)
                )
                if before > 0 and after < before:
                    expected += 1 + max(0, 4 - after)
            actual = 0
            for best, closest in zip(state["remaining"], state["closest"]):
                if candidate in closest:
                    actual += 1 + max(0, 4 - (best - 1))
            assert actual == expected, (trial, candidate, actual, expected)

    # ── 8. Reserved stake for a selection that never joined is refunded ──
    from settlement import release_orphan_reservations

    db.collection("users").document("refund-1").set({"play_wallet": 10.0})
    db.collection("rounds").document("layout-orphan").set({
        "status": "playing",
        "stake": 10,
        "players": {},
        "player_count": 1,
        "pending_reservations": {"refund-1": [5]},
        "called_numbers": [],
    })
    released = release_orphan_reservations(db, "layout-orphan")
    assert released.get("ok") is True, released
    refunded_user = db.collection("users").document("refund-1").get().to_dict()
    assert refunded_user["play_wallet"] == 20.0, refunded_user
    cleared = db.collection("rounds").document("layout-orphan").get().to_dict()
    assert cleared["pending_reservations"]["refund-1"] == [], cleared
    # Retrying must never credit the same reservation twice.
    release_orphan_reservations(db, "layout-orphan")
    assert db.collection("users").document("refund-1").get().to_dict()["play_wallet"] == 20.0

    db_engine.dispose()

print("cartela layout + winner timing regression check: PASS")
