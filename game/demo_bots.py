"""Admin-toggleable demo players for empty bingo rounds.

Demo players are ordinary ``users`` documents flagged with ``is_demo_bot`` so
the round engine, card validation and winner flow stay untouched. They are
excluded from real-user admin lists/stats and are only added while the admin
Bot Mode switch is enabled.
"""

from __future__ import annotations

import asyncio
import hashlib
import math
import random
import uuid
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

import firestore_db

logger = None
try:
    import logging

    logger = logging.getLogger(__name__)
except Exception:  # pragma: no cover
    pass

MAX_DEMO_BOTS = 100
DEMO_BOT_ID_BASE = 900_000_000_000
SUPPORTED_STAKES = (10, 20)
BOT_MODE_DOC = "demo_bots"
DEMO_WALLET_START = 100_000.0
DEMO_WALLET_FLOOR = 1_000.0
TOTAL_CARTELAS = 500
SELECTION_SECONDS = 45

_DEMO_FIRST_NAMES = [
    "Abebe", "Alem", "Betty", "Bekele", "Chaltu", "Dawit", "Eden", "Fikru",
    "Girma", "Hana", "Kebede", "Liya", "Mekdes", "Nahom", "Rahel", "Samuel",
    "Selam", "Tadesse", "Tigist", "Yonas",
]
_DEMO_LAST_NAMES = ["Tesfaye", "Bekele", "Kebede", "Girma", "Hailu"]


def demo_bot_profiles() -> List[dict]:
    """Return the stable pool of up to 100 demo player profiles."""
    profiles = []
    for index in range(MAX_DEMO_BOTS):
        first = _DEMO_FIRST_NAMES[index % len(_DEMO_FIRST_NAMES)]
        last = _DEMO_LAST_NAMES[(index // len(_DEMO_FIRST_NAMES)) % len(_DEMO_LAST_NAMES)]
        bot_id = DEMO_BOT_ID_BASE + index + 1
        profiles.append({
            "id": bot_id,
            "id_str": str(bot_id),
            "name": f"{first} {last}",
        })
    return profiles


DEMO_BOTS = demo_bot_profiles()
DEMO_BOT_IDS = {bot["id"] for bot in DEMO_BOTS}
DEMO_BOT_ID_STRINGS = {bot["id_str"] for bot in DEMO_BOTS}


def is_demo_bot_id(user_id) -> bool:
    try:
        return int(user_id) in DEMO_BOT_IDS
    except (TypeError, ValueError):
        return False


def is_demo_player(info) -> bool:
    return isinstance(info, dict) and bool(info.get("is_demo_bot"))


def is_bot_mode_enabled(db) -> bool:
    try:
        doc = db.collection("system").document("runtime").get()
        if not doc.exists:
            return False
        data = doc.to_dict() or {}
        return bool(
            data.get("bot_mode")
            or data.get("demo_bots_enabled")
            or data.get("demo_bot_mode")
        )
    except Exception:
        return False


def set_bot_mode(db, enabled: bool, updated_by: str = "admin") -> bool:
    enabled = bool(enabled)
    db.collection("system").document("runtime").set({
        "bot_mode": enabled,
        "demo_bots_enabled": enabled,
        "bot_mode_updated_at": datetime.now(tz=timezone.utc),
        "bot_mode_updated_by": updated_by,
    }, merge=True)
    return enabled


def ensure_demo_bot_accounts(db, force: bool = False) -> int:
    """Create the pool of synthetic player accounts once bot mode is used."""
    meta_ref = db.collection("system").document(BOT_MODE_DOC)
    if not force:
        try:
            meta = meta_ref.get()
            if meta.exists and int((meta.to_dict() or {}).get("provisioned", 0) or 0) >= MAX_DEMO_BOTS:
                return MAX_DEMO_BOTS
        except Exception:
            pass

    now = datetime.now(tz=timezone.utc)
    users = db.collection("users")
    for bot in DEMO_BOTS:
        ref = users.document(bot["id_str"])
        existing = ref.get()
        if existing.exists:
            data = existing.to_dict() or {}
            updates = {"is_demo_bot": True, "demo_bot": True, "updated_at": now}
            if float(data.get("play_wallet", 0) or 0) < DEMO_WALLET_FLOOR:
                updates["play_wallet"] = DEMO_WALLET_START
            ref.update(updates)
        else:
            ref.set({
                "user_id": bot["id"],
                "first_name": bot["name"],
                "username": "",
                "balance": 0,
                "play_wallet": DEMO_WALLET_START,
                "bonus": 0,
                "phone": "",
                "registered": True,
                "total_games": 0,
                "wins": 0,
                "losses": 0,
                "is_playing": False,
                "active_round_id": None,
                "active_round_ids": [],
                "awaiting_screenshot": False,
                "referred_by": None,
                "banned": False,
                "status": "active",
                "is_demo_bot": True,
                "demo_bot": True,
                "created_at": now,
                "updated_at": now,
            })
    meta_ref.set({
        "provisioned": MAX_DEMO_BOTS,
        "max_bots": MAX_DEMO_BOTS,
        "stakes": list(SUPPORTED_STAKES),
        "updated_at": now,
    }, merge=True)
    return MAX_DEMO_BOTS


def _round_target(round_id: str, stake: int) -> int:
    """Deterministic per-round demo population target (both stakes get players)."""
    digest = hashlib.sha256(f"demo-target:{round_id}:{stake}".encode("utf-8")).hexdigest()
    seed = int(digest[:12], 16)
    base = 40 if int(stake) <= 10 else 30
    span = 21 if int(stake) <= 10 else 21
    return base + (seed % span)


def _seed_rng(*parts) -> random.Random:
    digest = hashlib.sha256(":".join(str(part) for part in parts).encode("utf-8")).hexdigest()
    return random.Random(int(digest[:16], 16))


def _parse_deadline(value) -> Optional[datetime]:
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str):
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _round_bot_ids(round_data: dict) -> List[str]:
    players = round_data.get("players") or {}
    return [
        str(uid) for uid, info in players.items()
        if is_demo_player(info) or is_demo_bot_id(uid)
    ]


def _pick_cartelas(rng: random.Random, round_data: dict, blocked: set) -> List[int]:
    taken = {
        int(n) for n in (round_data.get("taken_cartelas") or [])
        if str(n).isdigit() and 1 <= int(n) <= TOTAL_CARTELAS
    }
    for pending_key in ("pending_selections", "pending_reservations"):
        pending = round_data.get(pending_key) or {}
        if isinstance(pending, dict):
            for numbers in pending.values():
                for n in numbers or []:
                    if str(n).isdigit() and 1 <= int(n) <= TOTAL_CARTELAS:
                        taken.add(int(n))
    for info in (round_data.get("players") or {}).values():
        for n in (info or {}).get("cartelas") or []:
            if str(n).isdigit() and 1 <= int(n) <= TOTAL_CARTELAS:
                taken.add(int(n))
    taken |= blocked
    available = [n for n in range(1, TOTAL_CARTELAS + 1) if n not in taken]
    if not available:
        return []
    # Demo players take one card so 100 demo users never show as >100 entries.
    return [rng.choice(available)]


def _top_up_bot(db, bot_id: str):
    try:
        db.collection("users").document(str(bot_id)).update({
            "play_wallet": DEMO_WALLET_START,
            "is_demo_bot": True,
            "demo_bot": True,
            "updated_at": datetime.now(tz=timezone.utc),
        })
    except Exception:
        pass


async def _add_bots_to_round(db, engine, round_id: str, candidates: List[dict], limit: int) -> List[str]:
    added_ids: List[str] = []
    if limit <= 0 or not candidates:
        return added_ids
    for bot in candidates[:limit]:
        # Re-read the round for each bot so concurrent real-player selections are
        # respected and never have a card stolen by a demo player.
        snap = await asyncio.to_thread(lambda rid=round_id: db.collection("rounds").document(rid).get())
        if not snap.exists:
            break
        round_data = snap.to_dict() or {}
        if round_data.get("status") != "selecting":
            break
        if any(
            bot["id_str"] == str(uid)
            for uid in (round_data.get("players") or {}).keys()
        ):
            continue
        rng = _seed_rng("demo-cards", round_id, bot["id"])
        joined = False
        for attempt in range(4):
            cards = _pick_cartelas(rng, round_data, set())
            if not cards:
                break
            result = await engine.join_round(
                round_id, bot["id"], cards, bot["name"]
            )
            if isinstance(result, dict) and not result.get("error"):
                added_ids.append(bot["id_str"])
                joined = True
                break
            error = str((result or {}).get("error", ""))
            if "Not enough balance" in error:
                await asyncio.to_thread(_top_up_bot, db, bot["id_str"])
                continue
            if "already taken" in error or "cancelled" in error or "no longer accepting" in error:
                snap = await asyncio.to_thread(lambda rid=round_id: db.collection("rounds").document(rid).get())
                if not snap.exists:
                    break
                round_data = snap.to_dict() or {}
                if round_data.get("status") != "selecting":
                    break
                continue
            break
        if not joined:
            # Another process may have filled the round/card; move on.
            continue
    return added_ids


async def sync_demo_bots(db, engine) -> dict:
    """One monitor tick: populate active 10/20 ETB rounds while bot mode is ON."""
    if not is_bot_mode_enabled(db):
        cleaned = await asyncio.to_thread(cleanup_selecting_demo_bots, db)
        return {
            "enabled": False,
            "rounds_created": [],
            "rounds_changed": [],
            "rounds_cleaned": cleaned,
            "demo_players": 0,
        }

    await asyncio.to_thread(ensure_demo_bot_accounts, db)

    created_ids: List[str] = []
    for stake in SUPPORTED_STAKES:
        active = await engine.get_active_round(stake)
        if active is None:
            try:
                result = await engine.create_round(stake=stake)
                if result.get("id"):
                    created_ids.append(result["id"])
            except Exception as exc:
                if logger:
                    logger.warning("[DemoBots] create round stake=%s failed: %s", stake, exc)

    # Load every active round so a demo account only occupies one active round.
    def _read_active():
        return list(
            db.collection("rounds")
            .where("status", "in", ["selecting", "playing"])
            .get()
        )

    try:
        active_docs = await asyncio.to_thread(_read_active)
    except Exception:
        active_docs = []

    active_rounds = [{"id": doc.id, **(doc.to_dict() or {})} for doc in active_docs]
    occupied = set()
    for rd in active_rounds:
        occupied.update(_round_bot_ids(rd))

    changed: List[str] = []
    selecting = sorted(
        [rd for rd in active_rounds if rd.get("status") == "selecting" and rd.get("stake") in SUPPORTED_STAKES],
        key=lambda rd: (int(rd.get("stake") or 0), str(rd.get("id"))),
    )

    for round_data in selecting:
        rid = str(round_data["id"])
        stake = int(round_data.get("stake") or 10)
        current_bots = _round_bot_ids(round_data)
        target = _round_target(rid, stake)
        remaining_budget = max(0, MAX_DEMO_BOTS - len(occupied))
        desired = min(target, len(current_bots) + remaining_budget)
        needed = max(0, desired - len(current_bots))
        if needed <= 0:
            continue
        deadline = _parse_deadline(round_data.get("selection_deadline"))
        now = datetime.now(tz=timezone.utc)
        if deadline is not None and deadline <= now:
            continue
        seconds_left = max(5.0, (deadline - now).total_seconds()) if deadline else float(SELECTION_SECONDS)
        ticks_left = max(1, int(math.ceil(seconds_left / 5.0)))
        batch = max(2, min(12, int(math.ceil(needed / ticks_left))))
        batch = min(batch, remaining_budget, needed)

        rng = _seed_rng("demo-pick", rid, len(occupied), len(current_bots))
        candidate_ids = [
            bot for bot in DEMO_BOTS
            if bot["id_str"] not in occupied and bot["id_str"] not in set(current_bots)
        ]
        rng.shuffle(candidate_ids)
        added_ids = await _add_bots_to_round(db, engine, rid, candidate_ids, batch)
        if added_ids:
            occupied.update(added_ids)
            changed.append(rid)

    # Freshly-created rounds always need their game loop / broadcasts, even if
    # no bot was added yet (for example when the pool is temporarily full).
    for rid in created_ids:
        if rid not in changed:
            changed.append(rid)

    return {
        "enabled": True,
        "rounds_created": created_ids,
        "rounds_changed": changed,
        "rounds_cleaned": [],
        "demo_players": len(occupied),
    }


def cleanup_selecting_demo_bots(db) -> List[str]:
    """Remove demo players from selecting rounds (used when Bot Mode is turned off)."""
    changed: List[str] = []
    try:
        docs = list(db.collection("rounds").where("status", "==", "selecting").get())
    except Exception:
        return changed

    for snapshot in docs:
        rid = snapshot.id
        initial = snapshot.to_dict() or {}
        if not _round_bot_ids(initial):
            continue

        def _apply(transaction, round_id=rid):
            round_ref = db.collection("rounds").document(round_id)
            round_doc = transaction.get(round_ref)
            if not round_doc.exists:
                return {"changed": False}
            data = round_doc.to_dict() or {}
            if data.get("status") != "selecting":
                return {"changed": False}
            players = dict(data.get("players") or {})
            removed = []
            kept = {}
            for uid, info in players.items():
                if is_demo_player(info) or is_demo_bot_id(uid):
                    removed.append(str(uid))
                else:
                    kept[uid] = info
            if not removed:
                return {"changed": False}

            pending_selections = data.get("pending_selections") or {}
            if isinstance(pending_selections, dict):
                pending_selections = {
                    uid: numbers for uid, numbers in pending_selections.items()
                    if uid not in removed
                }
            pending_reservations = data.get("pending_reservations") or {}
            if isinstance(pending_reservations, dict):
                pending_reservations = {
                    uid: numbers for uid, numbers in pending_reservations.items()
                    if uid not in removed
                }

            if not kept:
                transaction.update(round_ref, {
                    "status": "completed",
                    "players": {},
                    "player_count": 0,
                    "taken_cartelas": [],
                    "pending_selections": {},
                    "pending_reservations": {},
                    "winners": [],
                    "winner_name": "No players",
                    "prize_per_winner": 0,
                    "admin_profit": 0,
                    "payout_processed": True,
                    "demo_cleaned": True,
                    "completed_at": datetime.now(tz=timezone.utc),
                })
            else:
                taken = sorted({
                    int(card)
                    for info in kept.values()
                    for card in ((info or {}).get("cartelas") or [])
                    if str(card).isdigit() and 1 <= int(card) <= TOTAL_CARTELAS
                })
                updated = {
                    "players": kept,
                    "player_count": len(taken),
                    "taken_cartelas": taken,
                    "pending_selections": pending_selections,
                    "pending_reservations": pending_reservations,
                }
                transaction.update(round_ref, updated)
            return {"changed": True, "removed": removed}

        try:
            result = firestore_db.run_idempotent(
                f"demo-cleanup:{rid}:{uuid.uuid4().hex}",
                "demo_bot_cleanup",
                _apply,
                lock_key=f"round:{rid}",
            )
        except Exception as exc:
            if logger:
                logger.warning("[DemoBots] cleanup failed for %s: %s", rid, exc)
            continue
        if result.get("changed"):
            changed.append(rid)
    return changed
