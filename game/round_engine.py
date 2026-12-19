"""
Aki Bingo — Round-Based Multiplayer Engine
=============================================
Manages 500 fixed cartelas, round lifecycle, number calling, bingo checking,
and prize distribution.
"""

import random
import secrets
import hashlib
import os
import asyncio
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import List, Dict, Optional, Tuple
from firestore_db import (
    FieldFilter,
    transactional as firestore_transactional,
    run_idempotent,
    Increment,
    ArrayUnion,
)
from firestore_db import MockFirestoreClient
from settlement import _active_round_ids, _active_round_state

logger = logging.getLogger(__name__)


# ─── Constants ───
TOTAL_CARTELAS = 500
GRID_SIZE = 25                   # 5×5 flat card contract (row-major)
# Bump this whenever _generate_cartela_flat or get_cartela_patterns changes the
# meaning of a flat index. Stored master cartelas carry both the version and a
# generator fingerprint so a stale layout is detected and regenerated instead of
# silently disagreeing with the client and the winner math.
CARTELA_LAYOUT_VERSION = 2
DEFAULT_STAKE = 10
VALID_STAKES = [10, 20]
DERASH_RATIO = 0.80             # 80% of pool is paid as Derash
ADMIN_CUT_RATIO = 0.20          # 20% of pool goes to admin
SELECTION_DURATION = 45          # seconds for card selection phase
NUMBER_CALL_INTERVAL = 3        # seconds between each called number (3s countdown)
MAX_CARTELAS_PER_PLAYER = 2
# Keep the server's caller-board order explicit. The UI renders these five
# groups vertically under B/I/N/G/O; winner prediction must use the same
# canonical caller sequence, not an implicit row-oriented list.
CALLER_BOARD_COLUMNS = {
    'B': tuple(range(1, 16)),
    'I': tuple(range(16, 31)),
    'N': tuple(range(31, 46)),
    'G': tuple(range(46, 61)),
    'O': tuple(range(61, 76)),
}
CALLER_BOARD_ORDER = tuple(
    number
    for letter in ('B', 'I', 'N', 'G', 'O')
    for number in CALLER_BOARD_COLUMNS[letter]
)
BINGO_NUMBERS = CALLER_BOARD_ORDER    # 1-75, column-major caller-board order
GAME_LENGTH_RANGE = (15, 30)    # random target: each round ends between 15-30 numbers

_CARTELA_CACHE = {}   # Global cache: cartela_number -> flat cartela list
_PATTERN_CACHE = {}    # Global cache: tuple(flat_cartela) -> list of patterns
_SECURE_RANDOM = secrets.SystemRandom()  # server-side unpredictable choices


def _generate_cartela_flat(seed: int) -> List[int]:
    """Generate a deterministic 5×5 bingo card as a flat 25-int list.

    Layout contract (shared with dashboard-react/client/src/lib/cartelaFallback.ts):
      flat[row * 5 + column] -> value for B/I/N/G/O column `column`, row `row`
      columns are drawn from their own pool: B 1-15, I 16-30, N 31-45,
      G 46-60, O 61-75, and the center index 12 is the free space (0).
    Changing the fill order or the sample order changes every card, so it must
    also bump CARTELA_LAYOUT_VERSION.
    """
    rng = random.Random(seed)
    cols = {
        'B': rng.sample(range(1, 16), 5),
        'I': rng.sample(range(16, 31), 5),
        'N': rng.sample(range(31, 46), 5),
        'G': rng.sample(range(46, 61), 5),
        'O': rng.sample(range(61, 76), 5),
    }
    flat: List[int] = []
    for row_idx in range(5):
        flat.append(cols['B'][row_idx])
        flat.append(cols['I'][row_idx])
        # Free center space
        flat.append(0 if row_idx == 2 else cols['N'][row_idx])
        flat.append(cols['G'][row_idx])
        flat.append(cols['O'][row_idx])
    return flat


def _cartela_generator_signature() -> str:
    """Fingerprint of the generated card layout for the current version."""
    sample: List[int] = []
    for seed in (1337, 2674, 4011, 5348):
        sample.extend(_generate_cartela_flat(seed))
    digest = hashlib.sha256(repr(sample).encode('utf-8')).hexdigest()[:16]
    return f"cartela-v{CARTELA_LAYOUT_VERSION}-{digest}"


CARTELA_GENERATOR_SIGNATURE = _cartela_generator_signature()


def _parse_dt(value):
    """Parse a stored datetime (ISO string or datetime) into a tz-aware datetime."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace('Z', '+00:00'))
        except (ValueError, TypeError):
            return None
    return None


def _grid_next_number_at(game_started_at, calls_made: int) -> datetime:
    """
    Strict 3s cadence: the deadline for the NEXT call is anchored to the round's
    game_started_at, not to when the previous call finished. This keeps intervals
    exactly NUMBER_CALL_INTERVAL apart across the whole round (no drift) and makes
    every device's countdown agree on the same absolute timeline.
    """
    started = _parse_dt(game_started_at)
    now = datetime.now(tz=timezone.utc)
    minimum_deadline = now + timedelta(seconds=NUMBER_CALL_INTERVAL)
    if started is None:
        return minimum_deadline
    anchored_deadline = started + timedelta(seconds=(calls_made + 1) * NUMBER_CALL_INTERVAL)
    # Preserve the anchored cadence when processing is on time; otherwise give
    # the client a full visible interval instead of publishing an expired timer.
    return max(anchored_deadline, minimum_deadline)

class RoundEngine:
    def __init__(self, db):
        self.db = db
        self.master_ref = db.collection('cartelas_master')
        self.rounds_ref = db.collection('rounds')
        self._round_locks = {}
        self._user_locks = {}
        self._player_cartela_cache = {}  # round_id -> (players signature, prepared cards)

    # ═══════════════════════════════════════════════════════════════
    # Cartela Generation (one-time, admin-triggered)
    # ═══════════════════════════════════════════════════════════════
    def _generate_single_cartela(self, seed: int) -> List[int]:
        """Generate a deterministic 5×5 bingo card as flat 25-int list.
        Uses seed so the same cartela number always produces the same card."""
        return _generate_cartela_flat(seed)

    @staticmethod
    def cartela_layout_current(data: dict) -> bool:
        """True when a stored master cartela matches the active layout contract."""
        try:
            version = int((data or {}).get('layout_version') or 0)
        except (TypeError, ValueError):
            version = 0
        return (
            version == CARTELA_LAYOUT_VERSION
            and (data or {}).get('generator_signature') == CARTELA_GENERATOR_SIGNATURE
        )

    def _invalidate_cartela_caches(self) -> None:
        """Drop every process-local card/pattern cache after a regeneration."""
        _CARTELA_CACHE.clear()
        _PATTERN_CACHE.clear()
        self._player_cartela_cache.clear()

    def layout_status(self) -> dict:
        """Report whether the whole stored master set matches the generator.

        The whole set is inspected, not just the first document: a partially
        written or mixed generation must count as stale, otherwise the engine can
        validate a card the app never renders.
        """
        base = {'layout_version': CARTELA_LAYOUT_VERSION,
                'generator_signature': CARTELA_GENERATOR_SIGNATURE}
        try:
            docs = list(self.master_ref.get())
        except Exception as exc:
            logger.warning(f"Cartela layout status check failed: {exc}")
            return {**base, 'status': 'unknown', 'count': 0, 'current': 0}
        total = len(docs)
        current = sum(1 for doc in docs if self.cartela_layout_current(doc.to_dict()))
        if total == 0:
            status = 'missing'
        elif total == TOTAL_CARTELAS and current == total:
            status = 'current'
        else:
            status = 'stale'
        return {**base, 'status': status, 'count': total, 'current': current}

    def cartelas_ready(self) -> bool:
        """True when every card needed by the engine exists and is current."""
        return self.layout_status().get('status') == 'current'

    def _card_flat(self, cartela_number) -> List[int]:
        """Resolve a card number to its canonical flat layout.

        Stored master cartelas are a materialized copy of the deterministic
        generator. When a document is missing or was written by a retired
        layout, the generator is authoritative — the exact card the client
        renders as its fallback. That keeps the engine able to validate winners
        even while the master pool is empty or being rebuilt.
        """
        try:
            number = int(cartela_number)
        except (TypeError, ValueError):
            return []
        if number < 1 or number > TOTAL_CARTELAS:
            return []
        key = str(number)
        cached = _CARTELA_CACHE.get(key)
        if cached is not None:
            return cached
        try:
            doc = self.master_ref.document(key).get()
        except Exception as exc:
            logger.warning(f"[RoundEngine] cartela {key} lookup failed: {exc}")
            doc = None
        if doc is not None and doc.exists:
            data = doc.to_dict() or {}
            flat = data.get('cartela') or []
            if self.cartela_layout_current(data) and len(flat) == GRID_SIZE:
                _CARTELA_CACHE[key] = flat
                return flat
            logger.warning(
                "[RoundEngine] cartela %s is not on layout v%s — using the canonical card",
                key, CARTELA_LAYOUT_VERSION,
            )
        flat = _generate_cartela_flat(number * 1337)
        _CARTELA_CACHE[key] = flat
        return flat

    def _prime_card_cache(self, numbers) -> None:
        """Warm _CARTELA_CACHE for many cards with one batched query.

        Resolving cards one by one costs one database roundtrip each, which on a
        remote database is hundreds of milliseconds. A round with 40 cards would
        spend seconds before its first number is called, long enough to miss the
        call cadence. A single ``number in (...)`` query fills the cache instead;
        cards that are absent or stale are still served by the canonical
        generator through _card_flat.
        """
        wanted = []
        for value in numbers or ():
            try:
                number = int(value)
            except (TypeError, ValueError):
                continue
            if not 1 <= number <= TOTAL_CARTELAS:
                continue
            if str(number) not in _CARTELA_CACHE:
                wanted.append(number)
        if not wanted:
            return
        wanted = sorted(set(wanted))
        try:
            if len(wanted) == TOTAL_CARTELAS:
                docs = list(self.master_ref.get())
            else:
                docs = list(self.master_ref.where('number', 'in', wanted).get())
        except Exception as exc:
            # The per-card fallback still resolves everything correctly, just
            # with more roundtrips.
            logger.warning(f"[RoundEngine] bulk cartela warm-up failed: {exc}")
            return
        for doc in docs:
            data = doc.to_dict() or {}
            try:
                number = int(data.get('number') or doc.id)
            except (TypeError, ValueError):
                continue
            flat = data.get('cartela') or []
            if self.cartela_layout_current(data) and len(flat) == GRID_SIZE:
                _CARTELA_CACHE[str(number)] = flat

    def _retire_cartela_documents(self, doc_ids) -> int:
        """Delete documents that are not part of the canonical 1..500 set."""
        removed = 0
        for doc_id in doc_ids:
            try:
                self.master_ref.document(str(doc_id)).delete()
                removed += 1
            except Exception as exc:
                logger.error(f"[CART-DBG] Failed to retire cartela {doc_id}: {exc}")
        return removed

    async def generate_all_cartelas(self) -> dict:
        """Generate 500 fixed cartelas in cartelas_master. Idempotent."""
        return await asyncio.to_thread(self._generate_all_cartelas_sync)

    def _generate_all_cartelas_sync(self) -> dict:
        """Materialize the 500 master cartelas without ever emptying the set.

        Cards are deterministic, so overwriting the documents in place is
        enough. The earlier implementation deleted every stored card before
        writing the new ones; when the process was suspended mid-migration the
        collection was left empty and the engine could no longer pick a winning
        pattern at all. Overwriting keeps a usable card set at every instant.
        """
        import threading, time as _time
        t_start = _time.monotonic()
        logger.info(f"[CART-DBG] _sync ENTERED thread={threading.current_thread().name}")

        expected_ids = {str(number) for number in range(1, TOTAL_CARTELAS + 1)}
        existing_docs = list(self.master_ref.get())
        current_ids = {
            doc.id for doc in existing_docs
            if self.cartela_layout_current(doc.to_dict())
        }
        logger.info(
            "[CART-DBG] Found %s stored cartelas, %s on layout v%s",
            len(existing_docs), len(current_ids), CARTELA_LAYOUT_VERSION,
        )

        # Drop generation leftovers, duplicates or out-of-range documents, but
        # only after the canonical ids are already present and current.
        if current_ids >= expected_ids:
            retired = self._retire_cartela_documents(
                [doc.id for doc in existing_docs if doc.id not in expected_ids]
            )
            if retired:
                self._invalidate_cartela_caches()
            return {'status': 'already_exists', 'count': len(expected_ids),
                    'layout_version': CARTELA_LAYOUT_VERSION,
                    'generator_signature': CARTELA_GENERATOR_SIGNATURE}

        status = 'regenerated' if existing_docs else 'generated'
        logger.warning(
            "[CART-DBG] Materializing %s cartelas (layout v%s %s); %s of them already current",
            TOTAL_CARTELAS, CARTELA_LAYOUT_VERSION, CARTELA_GENERATOR_SIGNATURE,
            len(current_ids),
        )

        batch_size = 100
        generated = 0
        for start in range(1, TOTAL_CARTELAS + 1, batch_size):
            t_batch = _time.monotonic()
            batch = self.db.batch(skip_events=True)
            end = min(start + batch_size, TOTAL_CARTELAS + 1)
            for num in range(start, end):
                doc_ref = self.master_ref.document(str(num))
                batch.set(doc_ref, {
                    'number': num,
                    'cartela': _generate_cartela_flat(num * 1337),
                    'layout_version': CARTELA_LAYOUT_VERSION,
                    'generator_signature': CARTELA_GENERATOR_SIGNATURE,
                    'generated_at': datetime.now(tz=timezone.utc),
                })
                generated += 1
            batch.commit()
            logger.info(f"[CART-DBG] Batch {start}-{end-1} committed in {round(_time.monotonic()-t_batch, 2)}s ({generated}/{TOTAL_CARTELAS})")

        retired = self._retire_cartela_documents(
            [doc.id for doc in existing_docs if doc.id not in expected_ids]
        )
        self._invalidate_cartela_caches()
        total = round(_time.monotonic() - t_start, 2)
        logger.info(f"[CART-DBG] Materialized {generated} cartelas in {total}s")
        return {'status': status,
                'count': len(expected_ids),
                'retired': retired,
                'layout_version': CARTELA_LAYOUT_VERSION,
                'generator_signature': CARTELA_GENERATOR_SIGNATURE}

    async def get_all_cartelas(self) -> List[dict]:
        """Return a complete 1..500 card set, materialized or canonical.

        The picker must never be emptier than the engine's view of the pool. If
        the master collection was never generated (or is mid-rebuild), the
        canonical generator fills the gaps with the same cards a round would use.
        """
        docs = list(self.master_ref.get())
        stored = {}
        for doc in docs:
            data = doc.to_dict() or {}
            try:
                number = int(data.get('number') or doc.id)
            except (TypeError, ValueError):
                continue
            stored[number] = (doc.id, data)
        cartelas = []
        for number in range(1, TOTAL_CARTELAS + 1):
            entry = stored.get(number)
            if entry and self.cartela_layout_current(entry[1]):
                cartelas.append(self._cartela_payload(entry[0], entry[1]))
            else:
                cartelas.append(self._canonical_payload(number))
        return cartelas

    async def get_cartela(self, number: int) -> Optional[dict]:
        """Get a single cartela by number, falling back to the canonical card."""
        try:
            number = int(number)
        except (TypeError, ValueError):
            return None
        if number < 1 or number > TOTAL_CARTELAS:
            return None
        doc = self.master_ref.document(str(number)).get()
        if doc.exists:
            data = doc.to_dict() or {}
            if self.cartela_layout_current(data):
                return self._cartela_payload(doc.id, data)
            logger.warning(
                "[RoundEngine] serving canonical cartela %s (stored copy is not on layout v%s)",
                number, CARTELA_LAYOUT_VERSION,
            )
        return self._canonical_payload(number)

    @staticmethod
    def _canonical_payload(number: int) -> dict:
        """The generator card for a number, in the same shape as a stored one."""
        return {
            'id': str(number),
            'number': int(number),
            'cartela': _generate_cartela_flat(int(number) * 1337),
            'layout_version': CARTELA_LAYOUT_VERSION,
            'generator_signature': CARTELA_GENERATOR_SIGNATURE,
            'layout_ok': True,
            'canonical': True,
        }

    @staticmethod
    def _cartela_payload(doc_id: str, data: dict) -> dict:
        """Add the layout contract the server validated this card against.

        Clients use ``layout_ok`` to reject a card whose numbers came from a
        different generator instead of silently rendering a card the engine will
        never complete.
        """
        payload = {'id': doc_id, **(data or {})}
        payload['layout_version'] = CARTELA_LAYOUT_VERSION
        payload['layout_ok'] = RoundEngine.cartela_layout_current(data)
        return payload

    # ═══════════════════════════════════════════════════════════════
    # Round Lifecycle
    # ═══════════════════════════════════════════════════════════════
    @staticmethod
    def _expired_empty_selection(data: dict) -> bool:
        """Identify a dead selecting round that can be closed and replaced."""
        if data.get('status') != 'selecting' or int(data.get('player_count', 0) or 0) > 0:
            return False
        deadline = _parse_dt(data.get('selection_deadline'))
        if deadline is None or datetime.now(tz=timezone.utc) < deadline:
            return False
        for field in ('pending_selections', 'pending_reservations'):
            pending = data.get(field) or {}
            if isinstance(pending, dict) and any(values for values in pending.values() if values):
                return False
        return True

    async def get_active_round(self, stake: int = DEFAULT_STAKE) -> Optional[dict]:
        """Find the newest non-expired selecting/playing round."""
        docs = list(self.rounds_ref
                   .where('status', 'in', ['selecting', 'playing'])
                   .where('stake', '==', stake)
                   .order_by('created_at', 'DESCENDING')
                   .limit(1)
                   .get())
        if docs:
            doc = docs[0]
            data = doc.to_dict()
            if self._expired_empty_selection(data):
                return None
            return {'id': doc.id, **data}
        return None

    async def create_round(self, stake: int = DEFAULT_STAKE) -> dict:
        """Create a new round in 'selecting' state."""
        if stake not in VALID_STAKES:
            stake = DEFAULT_STAKE

        def _apply(transaction):
            # The account lock makes the active-round check and creation one
            # cross-process critical section. A read-then-write check here can
            # otherwise create two same-stake rounds under simultaneous joins.
            active_query = (self.rounds_ref
                            .where('status', 'in', ['selecting', 'playing'])
                            .where('stake', '==', stake)
                            .order_by('created_at', 'DESCENDING')
                            .limit(1))
            active_docs = list(transaction.query(active_query).get())
            if active_docs:
                doc = active_docs[0]
                existing = doc.to_dict()
                if not self._expired_empty_selection(existing):
                    return {'id': doc.id, **existing}
                # A player entering exactly at the 45-second boundary must not
                # inherit an expired empty round. Close this disposable round
                # inside the same account-locked transaction before provisioning
                # its replacement, so concurrent entrants cannot receive it.
                now = datetime.now(tz=timezone.utc)
                transaction.update(self.rounds_ref.document(doc.id), {
                    'status': 'completed',
                    'winners': [],
                    'winner_name': 'No players',
                    'prize_per_winner': 0,
                    'admin_profit': 0,
                    'payout_processed': True,
                    'completed_at': now,
                })

            now = datetime.now(tz=timezone.utc)
            game_target = self.normalize_game_target()
            round_data = {
                'status': 'selecting',
                'stake': stake,
                'players': {},
                'player_count': 0,
                'taken_cartelas': [],
                'called_numbers': [],
                'winners': [],
                'prize_per_winner': 0,
                'admin_profit': 0,
                'game_target': game_target,
                'selection_deadline': now + timedelta(seconds=SELECTION_DURATION),
                'created_at': now,
                'completed_at': None,
            }
            doc_ref = self.rounds_ref.document()
            transaction.set(doc_ref, round_data)
            return {'id': doc_ref.id, **round_data}

        return await asyncio.to_thread(
            lambda: run_idempotent(
                f'round-create:{stake}:{uuid.uuid4().hex}',
                'round_create',
                _apply,
                lock_key=f'active-round:{stake}',
            )
        )

    def join_round_sync(self, round_id: str, user_id: int,
                        cartela_numbers: List[int], user_name: str,
                        require_pending: bool = False, pending_revision: int = 0) -> dict:
        """Synchronous implementation of player joining a round."""
        from settlement import join_round
        operation_key = (
            f"{round_id}:{user_id}:"
            f"{','.join(str(number) for number in cartela_numbers)}:"
            f"pending={int(require_pending)}:revision={int(pending_revision)}"
        )
        return join_round(
            self.db,
            round_id,
            user_id,
            cartela_numbers,
            user_name,
            max_cartelas=MAX_CARTELAS_PER_PLAYER,
            total_cartelas=TOTAL_CARTELAS,
            idempotency_key=operation_key,
            require_pending=require_pending,
            pending_revision=pending_revision,
        )
    async def join_round(self, round_id: str, user_id: int,
                         cartela_numbers: List[int], user_name: str,
                         require_pending: bool = False, pending_revision: int = 0) -> dict:
        """Player joins a round with chosen cartelas (max 2).
        Serialized per round via asyncio.Lock to prevent DB lock contention and RAM spikes under high concurrency.
        """
        if user_id not in self._user_locks:
            self._user_locks[user_id] = asyncio.Lock()
        if round_id not in self._round_locks:
            self._round_locks[round_id] = asyncio.Lock()

        # Lock the user first so wallet updates from two stake rounds serialize
        # in this gateway process. The database-level active-round list remains
        # the source of truth across restarts and separate services.
        async with self._user_locks[user_id]:
            async with self._round_locks[round_id]:
                return await asyncio.to_thread(
                    self.join_round_sync, round_id, user_id, cartela_numbers, user_name,
                    require_pending, pending_revision,
                )

    async def start_round(self, round_id: str) -> dict:
        """Transition round from 'selecting' to 'playing'."""
        round_doc = self.rounds_ref.document(round_id).get()
        if not round_doc.exists:
            return {'error': 'Round not found'}

        data = round_doc.to_dict()
        if data['status'] != 'selecting':
            return {'error': 'Round already started or completed'}

        # A round must have a usable card pool and no stake may stay reserved
        # for a selection that never became a join.
        try:
            if not self.cartelas_ready():
                await asyncio.to_thread(self._generate_all_cartelas_sync)
        except Exception as exc:
            logger.error(f"[RoundEngine] cartela repair before start failed: {exc}")
        try:
            from settlement import release_orphan_reservations
            await asyncio.to_thread(release_orphan_reservations, self.db, round_id)
        except Exception as exc:
            logger.error(f"[RoundEngine] reservation release before start failed: {exc}")

        player_count = data.get('player_count', 0)
        round_stake = data.get('stake', DEFAULT_STAKE)
        total_pool = player_count * round_stake
        derash = total_pool * DERASH_RATIO

        now = datetime.now(tz=timezone.utc)
        game_target = self.normalize_game_target(data.get('game_target'))
        self.rounds_ref.document(round_id).update({
            'status': 'playing',
            'game_target': game_target,
            'game_started_at': now,
            'derash': derash,
            'next_number_at': now + timedelta(seconds=NUMBER_CALL_INTERVAL),
            'pending_selections': {},
        })

        return {'status': 'playing', 'player_count': player_count, 'derash': derash, 'game_target': game_target}

    def normalize_game_target(self, game_target: Optional[int] = None) -> int:
        """Return a random call number between 15-30 where Phase 2
        (targeted winner making) begins. The exact game-end depends
        on how many extra calls Phase 2 needs to complete the target
        pattern (typically 0-2)."""
        min_calls, max_calls = GAME_LENGTH_RANGE
        if game_target is None:
            return _SECURE_RANDOM.randint(min_calls, max_calls)
        try:
            target = int(game_target)
        except (TypeError, ValueError):
            return _SECURE_RANDOM.randint(min_calls, max_calls)
        return max(min_calls, min(max_calls, target))

    def build_player_cartelas(self, players: Dict[str, dict], cache_key: Optional[str] = None) -> Dict[str, List[dict]]:
        """Load all cartelas + cached patterns for active players."""
        signature = tuple(sorted(
            (str(uid), tuple(sorted(int(number) for number in (info or {}).get('cartelas', []) if str(number).isdigit())))
            for uid, info in (players or {}).items()
        ))
        if cache_key:
            cached = self._player_cartela_cache.get(str(cache_key))
            if cached and cached[0] == signature:
                return cached[1]

        player_cartelas = {}
        # One batched query fills the cache for every card in play; without it a
        # cold build costs a roundtrip per card.
        self._prime_card_cache(
            cnum
            for p_info in (players or {}).values()
            for cnum in ((p_info or {}).get('cartelas') or [])
        )
        for uid_str, p_info in (players or {}).items():
            entries = []
            for cnum in (p_info or {}).get('cartelas', []):
                # _card_flat returns the stored card when it is current and the
                # canonical generator card otherwise, so an empty or partially
                # migrated master pool never removes a player's line from play.
                flat = self._card_flat(cnum)
                if not flat:
                    continue
                entries.append({
                    'cartela_number': int(cnum),
                    'flat': flat,
                    'patterns': self.get_cartela_patterns(flat),
                })
            player_cartelas[uid_str] = entries
        if cache_key:
            self._player_cartela_cache[str(cache_key)] = (signature, player_cartelas)
            while len(self._player_cartela_cache) > 32:
                self._player_cartela_cache.pop(next(iter(self._player_cartela_cache)))
        return player_cartelas

    def _entry_patterns(self, entry: dict) -> List[List[int]]:
        patterns = entry.get('patterns')
        if patterns is None:
            patterns = self.get_cartela_patterns(entry.get('flat', []))
            entry['patterns'] = patterns
        return patterns

    def _has_winner(self, patterns: List[List[int]], called_set: set) -> bool:
        for pattern in patterns:
            if all(n in called_set for n in pattern):
                return True
        return False

    def evaluate_winners(self, player_cartelas: Dict[str, List[dict]],
                          called_numbers: List[int]) -> List[dict]:
        """Return at most one winning cartela for each player.

        A player may own two cartelas, but the round engine exposes only one
        canonical cartela candidate for that player. The atomic completion
        transaction still decides the single round winner and persists exactly
        one winning_cartela.
        """
        called_set = set(called_numbers)
        winners = []
        for uid_str, cartelas in player_cartelas.items():
            winning_numbers = sorted(
                int(entry.get('cartela_number', 0))
                for entry in cartelas
                if self._has_winner(self._entry_patterns(entry), called_set)
            )
            if winning_numbers:
                winners.append({'user_id': uid_str, 'cartela_number': winning_numbers[0]})
        return winners

    def _winner_sort_key(self, user_id: str, cartela_number: int, players: Dict[str, dict]) -> Tuple[str, int, str]:
        joined_at = (players or {}).get(user_id, {}).get('joined_at') or "9999-12-31T23:59:59"
        return (str(joined_at), int(cartela_number), str(user_id))

    def choose_single_winner(
        self,
        winners: List[dict],
        players: Dict[str, dict],
        round_id: Optional[str] = None,
        call_count: Optional[int] = None,
    ) -> Optional[dict]:
        """Choose one valid winner without favoring join order.

        The round engine still stores exactly one player and one cartela, but a
        simultaneous valid hit is resolved from a server-only HMAC selection
        over the canonical candidate list. This avoids the previous first-join
        bias while keeping the result deterministic for retries.
        """
        if not winners:
            return None
        candidates = sorted(
            winners,
            key=lambda item: self._winner_sort_key(
                str(item.get('user_id', '')),
                int(item.get('cartela_number', 0)),
                players,
            ),
        )
        if len(candidates) == 1 or round_id is None:
            return candidates[0]
        import hashlib, hmac
        secret = str(
            os.getenv('NUMBER_DRAW_SECRET')
            or os.getenv('JWT_SECRET')
            or 'local-development-draw-secret'
        )
        digest = hmac.new(
            secret.encode('utf-8'),
            f"winner:{round_id}:{int(call_count or 0)}".encode('utf-8'),
            hashlib.sha256,
        ).digest()
        return candidates[int.from_bytes(digest[:8], 'big') % len(candidates)]

    def choose_single_winning_cartela(self, round_id: str, user_id: int,
                                      winning_cartelas: List[int], call_count: int) -> Optional[int]:
        """Choose one winning card for a player who has multiple valid cards.

        The choice is derived from the server-only draw secret and round state,
        not from card number ordering or a client claim, so a second card can
        never produce a second winning outcome while the choice remains fair.
        """
        candidates = sorted({int(number) for number in winning_cartelas})
        if not candidates:
            return None
        import hashlib, hmac
        secret = str(os.getenv('NUMBER_DRAW_SECRET') or os.getenv('JWT_SECRET') or 'local-development-draw-secret')
        digest = hmac.new(
            secret.encode('utf-8'),
            f"winner-card:{round_id}:{int(user_id)}:{int(call_count)}".encode('utf-8'),
            hashlib.sha256,
        ).digest()
        return candidates[int.from_bytes(digest[:8], 'big') % len(candidates)]

    def _candidate_progress(self, player_cartelas: Dict[str, List[dict]],
                             simulated_called: List[int]) -> int:
        """Return the minimum number of additional calls needed for ANY player
        to complete a winning pattern with these called numbers.
        Lower = closer to a real bingo. 0 means a winner already exists."""
        called_set = set(simulated_called)
        min_missing = 999
        for uid_str, cartelas in player_cartelas.items():
            for entry in cartelas:
                for pattern in self._entry_patterns(entry):
                    missing = 0
                    for n in pattern:
                        if n not in called_set:
                            missing += 1
                            if missing >= min_missing:
                                break
                    if missing == 0:
                        return 0
                    if missing < min_missing:
                        min_missing = missing
        return min_missing

    def _select_predetermined_winner(self, player_cartelas: Dict[str, List[dict]]) -> Optional[dict]:
        """Pick a random player and a random winning pattern from their cartela.
        This guarantees a winner exists — the engine just calls their remaining numbers in Phase 2."""
        if not player_cartelas:
            return None
        user_ids = list(player_cartelas.keys())
        _SECURE_RANDOM.shuffle(user_ids)
        for winner_uid in user_ids:
            entries = player_cartelas.get(winner_uid) or []
            if not entries:
                continue
            entry = _SECURE_RANDOM.choice(entries)
            patterns = self._entry_patterns(entry)
            if not patterns:
                continue
            pattern = _SECURE_RANDOM.choice(patterns)
            return {
                'user_id': winner_uid,
                'cartela_number': entry['cartela_number'],
                'pattern': pattern,
            }
        logger.warning("No usable cartela pattern available for predetermined winner")
        return None

    @staticmethod
    def _target_winner_reachable(target_winner: dict, player_cartelas: Dict[str, List[dict]]) -> bool:
        """True when every number of the stored target pattern is on the card."""
        try:
            pattern = [int(n) for n in (target_winner or {}).get('pattern', []) or []]
        except (TypeError, ValueError):
            return False
        if not pattern:
            return True
        uid = str((target_winner or {}).get('user_id'))
        entries = player_cartelas.get(uid) or []
        if not entries:
            return False
        wanted = (target_winner or {}).get('cartela_number')
        entry = None
        if wanted is not None:
            try:
                wanted_int = int(wanted)
            except (TypeError, ValueError):
                wanted_int = None
            if wanted_int is not None:
                for candidate in entries:
                    if int(candidate.get('cartela_number', 0)) == wanted_int:
                        entry = candidate
                        break
        entry = entry or entries[0]
        card_numbers = {int(n) for n in (entry.get('flat') or []) if int(n) != 0}
        return all(number in card_numbers for number in pattern)

    @staticmethod
    def _would_exceed_family_run(called_numbers: List[int], candidate: int, max_run: int = 2) -> bool:
        """Whether candidate would create more than max_run consecutive B/I/N/G/O calls."""
        family = (int(candidate) - 1) // 15
        run = 0
        for previous in reversed(called_numbers):
            if (int(previous) - 1) // 15 != family:
                break
            run += 1
        return run >= max_run

    @staticmethod
    def _family_spacer_budget(pattern: List[int], max_run: int = 2) -> int:
        """Reserve random separator calls needed for a same-column target pattern."""
        counts = [0] * 5
        for number in pattern or []:
            counts[(int(number) - 1) // 15] += 1
        dominant = max(counts, default=0)
        others = len(pattern or []) - dominant
        return max(0, (dominant + max_run - 1) // max_run - 1 - others)

    def _pick_target_winner(self, player_cartelas: Dict[str, List[dict]],
                             called_numbers: List[int],
                             players: Dict[str, dict]) -> Optional[dict]:
        """Pick a player/cartela/pattern closest to completion."""
        called_set = set(called_numbers)
        candidates = []
        for uid_str, cartelas in player_cartelas.items():
            for entry in cartelas:
                for pattern in self._entry_patterns(entry):
                    missing = [n for n in pattern if n not in called_set]
                    if not missing:
                        continue
                    candidates.append({
                        'user_id': uid_str,
                        'cartela_number': entry['cartela_number'],
                        'pattern': pattern,
                        'missing': len(missing),
                    })
        if not candidates:
            return None
        min_missing = min(c['missing'] for c in candidates)
        tier = [c for c in candidates if c['missing'] == min_missing]
        if not tier:
            return None
        return _SECURE_RANDOM.choice(tier)

    async def _db(self, call):
        """Run a sync DB call in a thread to avoid blocking the event loop."""
        return await asyncio.to_thread(call)

    async def call_number(self, round_id: str) -> Optional[int]:
        """Call the next number for the round.

        Runs the CPU-heavy predictor in a worker thread so the asyncio event loop
        stays responsive — this keeps Socket.IO broadcasts and the 3s cadence tight.
        """
        return await asyncio.to_thread(self._call_number_sync, round_id)

    def _phase1_state(self, player_cartelas: Dict[str, List[dict]],
                      called_set: set) -> dict:
        """Summarize what each candidate number would do in Phase 1.

        Returns three things, all computed once per card instead of once per
        candidate number:

        ``completions`` — numbers that would complete a line for some card, so
        they must not be called while Phase 1 is running;
        ``remaining``/``closest`` — the closest pattern's uncalled count per card
        and the numbers that would reduce it, used to score suspense.
        """
        remaining_counts = []
        closest_numbers = []
        completions = set()
        already_complete = False
        for cartelas in player_cartelas.values():
            for entry in cartelas:
                patterns = self._entry_patterns(entry)
                if not patterns:
                    continue
                remaining = [
                    [n for n in pattern if n not in called_set]
                    for pattern in patterns
                ]
                best = min(len(left) for left in remaining)
                if best <= 0:
                    already_complete = True
                    continue
                closest = set()
                for left in remaining:
                    if len(left) == best:
                        closest.update(left)
                    if len(left) == 1:
                        completions.add(left[0])
                remaining_counts.append(best)
                closest_numbers.append(closest)
        return {
            'remaining': remaining_counts,
            'closest': closest_numbers,
            'completions': completions,
            'already_complete': already_complete,
        }

    def _call_number_sync(self, round_id: str) -> Optional[int]:
        """Call a random safe number, then complete one random target card.

        Phase 1 runs before the durable round target and never permits any
        cartela to complete. Phase 2 calls the selected cartela's remaining
        pattern numbers, so one winner is reached at the stored random target
        between 15 and 30 calls. The expected-count transaction remains the
        final authority when more than one gateway process is active.
        """
        round_doc = self.rounds_ref.document(round_id).get()
        if not round_doc.exists:
            return None
        data = round_doc.to_dict()
        if data['status'] != 'playing':
            return None
        called = list(data.get('called_numbers', []))
        called_set = set(called)
        available = [n for n in BINGO_NUMBERS if n not in called_set]
        if not available:
            return None

        next_call_index = len(called) + 1
        game_target = self.normalize_game_target(data.get('game_target'))
        players = data.get('players', {})
        player_cartelas = self.build_player_cartelas(players, cache_key=round_id)
        number = available[0]
        target_winner = data.get('target_winner')
        target_replaced = False
        if target_winner and not self._target_winner_reachable(target_winner, player_cartelas):
            # The stored pattern no longer exists on the player's card (for
            # example after a cartela regeneration). Chasing it can never
            # complete a line, so the round would die at the call cap.
            logger.warning(
                "[RoundEngine] %s: stored target_winner is unreachable on the "
                "current cartelas — re-selecting a reachable target", round_id,
            )
            target_winner = self._select_predetermined_winner(player_cartelas)
            target_replaced = True
        if not target_winner:
            target_winner = self._select_predetermined_winner(player_cartelas)
        winning_pattern = set(target_winner.get('pattern', [])) if target_winner else set()
        if winning_pattern:
            # Phase 2 may need random separator calls to avoid three same-column
            # calls in a row. Reserve those, plus one possible separator from
            # the final Phase 1 streak, before setting the hard call deadline.
            spacer_budget = self._family_spacer_budget(list(winning_pattern))
            latest_safe_target = (
                GAME_LENGTH_RANGE[1] - len(winning_pattern) - spacer_budget - 1
            )
            game_target = min(game_target, latest_safe_target)

        # Phase 1: draw uniformly from safe calls. Do not specially withhold
        # the target pattern's numbers; doing so makes cards look conspicuously
        # close while one specific number appears to be delayed.
        if next_call_index < game_target:
            # Do not score or favor numbers by card progress: that made calls
            # cluster around a column (as if the game were predicting a card).
            # We only compute which calls must be held to prevent an early win.
            state = self._phase1_state(player_cartelas, called_set)
            family_candidates = [
                candidate for candidate in available
                if not self._would_exceed_family_run(called, candidate)
            ]

            safe_candidates = []
            if not state['already_complete']:
                completions = state['completions']
                safe_candidates = [
                    candidate for candidate in family_candidates
                    if candidate not in completions
                ]

            target_missing = [n for n in winning_pattern if n not in called_set]
            phase_two_slots = GAME_LENGTH_RANGE[1] - game_target + 1
            required_calls = (
                len(target_missing) + self._family_spacer_budget(target_missing) + 1
            )
            required_before_phase_two = max(0, required_calls - phase_two_slots)
            remaining_phase_one_calls = game_target - next_call_index
            forced_target = required_before_phase_two >= remaining_phase_one_calls
            if forced_target:
                candidates = [n for n in safe_candidates if n in winning_pattern]
            else:
                candidates = safe_candidates

            # Select uniformly from eligible calls with the secure RNG. The
            # winner timing constraints still apply, but card-progress scoring
            # no longer biases the visible sequence toward one column.
            choices = candidates or safe_candidates or family_candidates
            if not choices:
                logger.error(
                    "[RoundEngine] %s: no call satisfies the family-run limit",
                    round_id,
                )
                return None
            number = _SECURE_RANDOM.choice(choices)
        else:
            # Randomize target calls, but insert a safe random-family separator
            # whenever another target call would create a third same-column call.
            target_missing = [
                n for n in (target_winner or {}).get('pattern', [])
                if n not in called_set
            ]
            _SECURE_RANDOM.shuffle(target_missing)
            target_choices = [
                candidate for candidate in target_missing
                if not self._would_exceed_family_run(called, candidate)
            ]
            picked = target_choices[0] if target_choices else None
            if picked is not None:
                number = picked
            else:
                family_candidates = [
                    candidate for candidate in available
                    if not self._would_exceed_family_run(called, candidate)
                ]
                _SECURE_RANDOM.shuffle(family_candidates)
                for candidate in family_candidates:
                    simulated = called_set | {candidate}
                    if not any(
                        self._has_winner(self._entry_patterns(entry), simulated)
                        for cartelas in player_cartelas.values()
                        for entry in cartelas
                    ):
                        number = candidate
                        break
                else:
                    if family_candidates:
                        # A real Bingo by this point is still a valid round
                        # winner; preserve the family-call rule rather than
                        # emitting a third same-column call.
                        number = family_candidates[0]
                    else:
                        logger.error(
                            "[RoundEngine] %s: no call satisfies the family-run limit",
                            round_id,
                        )
                        return None

        from settlement import commit_round_number
        result = commit_round_number(
            self.db,
            round_id,
            len(called),
            number,
            game_target=game_target,
            target_winner=target_winner,
            force_target_winner=target_replaced,
        )
        return result.get('number')

    def get_cartela_patterns(self, flat_cartela: List[int]) -> List[List[int]]:
        """Return all winning patterns for a cartela, cached globally."""
        key = tuple(flat_cartela)
        cached = _PATTERN_CACHE.get(key)
        if cached is not None:
            return cached
        grid = [flat_cartela[i * 5:(i + 1) * 5] for i in range(5)]
        patterns = []
        patterns.extend([[n for n in row if n != 0] for row in grid])
        for col in range(5):
            patterns.append([grid[row][col] for row in range(5) if grid[row][col] != 0])
        patterns.append([grid[i][i] for i in range(5) if grid[i][i] != 0])
        patterns.append([grid[i][4 - i] for i in range(5) if grid[i][4 - i] != 0])
        patterns.append([flat_cartela[0], flat_cartela[4], flat_cartela[20], flat_cartela[24]])
        _PATTERN_CACHE[key] = patterns
        return patterns

    def check_bingo_for_cartela(self, flat_cartela: List[int],
                                 called_numbers: List[int]) -> bool:
        """Check bingo using cached patterns (no grid rebuild)."""
        called_set = set(called_numbers)
        for pattern in self.get_cartela_patterns(flat_cartela):
            if all(n in called_set for n in pattern):
                return True
        return False

    async def check_bingo(self, round_id: str, user_id: int) -> dict:
        """Check if a player has bingo in the current round."""
        round_doc = self.rounds_ref.document(round_id).get()
        if not round_doc.exists:
            return {'bingo': False, 'error': 'Round not found'}

        data = round_doc.to_dict()
        uid_str = str(user_id)
        player_info = data.get('players', {}).get(uid_str)
        if not player_info:
            return {'bingo': False, 'error': 'Player not in round'}

        called = data.get('called_numbers', [])
        winning_cartelas = []

        self._prime_card_cache(player_info.get('cartelas') or [])
        for cartela_num in player_info.get('cartelas', []):
            flat = self._card_flat(cartela_num)
            if not flat:
                continue
            if self.check_bingo_for_cartela(flat, called):
                winning_cartelas.append(cartela_num)

        canonical = self.choose_single_winning_cartela(round_id, user_id, winning_cartelas, len(called))
        return {'bingo': canonical is not None, 'winning_cartelas': [canonical] if canonical is not None else []}

    def _winning_cartelas_for_player(self, players: Dict[str, dict], user_id: int,
                                      called_numbers: List[int]) -> List[int]:
        """Return this joined player's currently winning cartelas in stable order."""
        player_info = (players or {}).get(str(user_id))
        if not player_info:
            return []
        called_set = set(called_numbers or [])
        winning = []
        self._prime_card_cache(player_info.get('cartelas') or [])
        for cartela_num in player_info.get('cartelas', []) or []:
            flat = self._card_flat(cartela_num)
            if not flat:
                continue
            if any(all(n in called_set for n in pattern)
                   for pattern in self.get_cartela_patterns(flat)):
                winning.append(int(cartela_num))
        return sorted(set(winning))

    def _complete_sync(self, round_id: str, user_id: int,
                       winning_cartela: Optional[int] = None,
                       completion_reason: str = 'bingo_claim',
                       expected_call_count: Optional[int] = None) -> dict:
        """Atomically choose one winner for a round; first valid completion wins."""
        claim_version = 'unknown' if expected_call_count is None else int(expected_call_count)
        operation_key = (
            f"round-winner:{round_id}:{user_id}:"
            f"{winning_cartela if winning_cartela is not None else 'any'}:{claim_version}"
        )

        def _apply(transaction):
            round_ref = self.rounds_ref.document(round_id)
            round_doc = transaction.get(round_ref)
            if not round_doc.exists:
                return {'ok': False, 'error': 'Round not found'}

            data = round_doc.to_dict()
            existing = [str(w) for w in (data.get('winners') or [])]
            if data.get('status') == 'completed':
                # Idempotent replay: expose the already authoritative winner so
                # competing clients never create a second winner.
                if len(existing) == 1:
                    return {
                        'ok': existing[0] == str(user_id),
                        'winner': existing[0] == str(user_id),
                        'winner_ids': [int(existing[0])],
                        'winner_name': data.get('winner_name', 'Player'),
                        'winning_cartela': data.get('winning_cartela'),
                        'prize_per_winner': data.get('prize_per_winner', 0),
                        'already_completed': True,
                        'error': None if existing[0] == str(user_id) else 'Another player already won',
                    }
                if not existing:
                    return {
                        'ok': False,
                        'winner': False,
                        'winner_ids': [],
                        'already_completed': True,
                        'error': 'Round already completed without a winner',
                    }
                return {'ok': False, 'error': 'Round contains invalid multiple winners'}
            if data.get('status') != 'playing':
                return {'ok': False, 'error': 'Round is not playing'}

            players = data.get('players', {}) or {}
            uid_str = str(user_id)
            if uid_str not in players:
                return {'ok': False, 'error': 'Player not in round'}

            winning = self._winning_cartelas_for_player(
                players, user_id, data.get('called_numbers', [])
            )
            if winning_cartela is not None:
                try:
                    requested_cartela = int(winning_cartela)
                except (TypeError, ValueError):
                    return {'ok': False, 'error': 'Invalid cartela number'}
                if requested_cartela not in winning:
                    return {'ok': False, 'error': 'Cartela is not a valid winner'}
                # A valid claim explicitly identifies the one canonical card;
                # the atomic round write prevents any second card from paying.
                canonical_cartela = requested_cartela
            elif winning:
                canonical_cartela = winning[0]
            else:
                return {'ok': False, 'error': 'Bingo is not valid yet'}

            now = datetime.now(tz=timezone.utc)
            player_name = players.get(uid_str, {}).get('name', 'Player')
            player_count = int(data.get('player_count', 0) or 0)
            stake = float(data.get('stake', DEFAULT_STAKE) or DEFAULT_STAKE)
            total_pool = player_count * stake
            transaction.update(round_ref, {
                'status': 'completed',
                'winners': [uid_str],
                'winner_name': player_name,
                'winning_cartela': canonical_cartela,
                'prize_per_winner': total_pool * DERASH_RATIO,
                'admin_profit': total_pool * ADMIN_CUT_RATIO,
                'completion_reason': completion_reason,
                'completed_at': now,
                # The payout is a separate idempotent transaction. Writing the
                # flag explicitly (false) means a crash in between is visible
                # to the monitor's repair query instead of leaving no field.
                'payout_processed': False,
            })
            return {
                'ok': True,
                'winner': True,
                'winner_ids': [int(user_id)],
                'winner_name': player_name,
                'winning_cartela': canonical_cartela,
                'prize_per_winner': total_pool * DERASH_RATIO,
                'already_completed': False,
            }

        return run_idempotent(
            operation_key,
            'round_winner_selection',
            _apply,
            lock_key=f'round:{round_id}',
        )

    async def complete_round(self, round_id: str, user_id: int,
                             winning_cartela: Optional[int] = None,
                             completion_reason: str = 'bingo_claim',
                             expected_call_count: Optional[int] = None) -> dict:
        """Atomically complete a round with exactly one validated winner."""
        if expected_call_count is None:
            snapshot = await asyncio.to_thread(self.rounds_ref.document(round_id).get)
            if snapshot.exists:
                expected_call_count = len(snapshot.to_dict().get('called_numbers', []) or [])
        return await asyncio.to_thread(
            self._complete_sync, round_id, user_id, winning_cartela,
            completion_reason, expected_call_count
        )

    async def claim_bingo(self, round_id: str, user_id: int,
                          winning_cartela: Optional[int] = None) -> dict:
        """Validate and claim Bingo; a losing claim never consumes the winner key."""
        round_doc = await asyncio.to_thread(self.rounds_ref.document(round_id).get)
        if not round_doc.exists:
            return {'ok': False, 'winner': False, 'error': 'Round not found'}
        data = round_doc.to_dict()
        if data.get('status') == 'completed':
            winners = [str(w) for w in (data.get('winners') or [])]
            same_player = bool(winners and winners[0] == str(user_id))
            stored_cartela = data.get('winning_cartela')
            requested_cartela = None
            if winning_cartela is not None:
                try:
                    requested_cartela = int(winning_cartela)
                except (TypeError, ValueError):
                    requested_cartela = -1
            same_cartela = requested_cartela is None or requested_cartela == stored_cartela
            return {
                'ok': same_player and same_cartela,
                'winner': same_player and same_cartela,
                'winner_ids': [int(winners[0])] if len(winners) == 1 else [],
                'winning_cartela': stored_cartela,
                'error': None if same_player and same_cartela else ('This round was won with another cartela' if same_player else 'Another player already won'),
            }
        current_winners = self._winning_cartelas_for_player(
            data.get('players', {}) or {}, user_id, data.get('called_numbers', [])
        )
        if winning_cartela is not None:
            try:
                if int(winning_cartela) not in current_winners:
                    return {'ok': False, 'winner': False, 'error': 'Cartela is not a valid winner'}
            except (TypeError, ValueError):
                return {'ok': False, 'winner': False, 'error': 'Invalid cartela number'}
        elif not current_winners:
            return {'ok': False, 'winner': False, 'error': 'Bingo is not valid yet'}
        result = await self.complete_round(
            round_id, user_id, winning_cartela, 'bingo_claim', len(data.get('called_numbers', []) or [])
        )
        if not result.get('ok'):
            return result
        payout = await self.end_round(round_id, result.get('winner_ids', []))
        if isinstance(payout, dict) and payout.get('error'):
            return {'ok': False, 'winner': False, 'error': payout['error']}
        return {**result, 'payout_processed': True}

    async def end_round(self, round_id: str, winner_ids: List[int]) -> dict:
        """End the round and distribute one authoritative winner payout.

        Multiple distinct winner IDs are rejected. Winner selection must happen
        through ``complete_round`` so a manual or stale caller cannot bypass
        called-number validation.
        """
        if not winner_ids:
            return {'error': 'A validated winner is required; use refund_no_winner for no-winner rounds'}
        if len({str(w) for w in winner_ids}) != 1:
            return {'error': 'Exactly one winner is required'}
        if winner_ids:
            completion = await self.complete_round(
                round_id, int(winner_ids[0]), None, 'manual_or_engine_completion'
            )
            if not completion.get('ok'):
                return completion
            winner_ids = completion.get('winner_ids') or winner_ids[:1]
        if round_id not in self._round_locks:
            self._round_locks[round_id] = asyncio.Lock()
        async with self._round_locks[round_id]:
            return await asyncio.to_thread(self._end_sync, round_id, winner_ids)

    def _end_sync(self, round_id: str, winner_ids: List[int]) -> dict:
        """Apply one payout atomically and return the same result on retry.

        The caller holds the in-process round lock; ``run_idempotent`` below
        provides the cross-process lock and exactly-once database guard.
        """
        operation_key = f"round-payout:{round_id}"

        def _apply(transaction):
            round_ref = self.rounds_ref.document(round_id)
            round_doc = transaction.get(round_ref)
            if not round_doc.exists:
                return {'error': 'Round not found'}

            data = round_doc.to_dict()
            if data.get('payout_processed'):
                return {
                    'status': 'completed',
                    'winners': [int(w) for w in (data.get('winners') or [])],
                    'winner_name': data.get('winner_name', 'Player'),
                    'prize_per_winner': data.get('prize_per_winner', 0),
                    'admin_profit': data.get('admin_profit', 0),
                    'already_processed': True,
                }
            if data.get('status') not in ('playing', 'completed'):
                return {'error': 'Round not in a valid state for ending'}

            player_count = data.get('player_count', 0)
            round_stake = data.get('stake', DEFAULT_STAKE)
            total_pool = player_count * round_stake
            derash = total_pool * DERASH_RATIO
            admin_profit = total_pool * ADMIN_CUT_RATIO

            # Only joined players may win, and duplicate IDs count once.
            players = data.get('players', {}) or {}
            valid_winner_ids = []
            seen_winners = set()
            for wid in winner_ids:
                wid_str = str(wid)
                if wid_str in players and wid_str not in seen_winners:
                    valid_winner_ids.append(int(wid))
                    seen_winners.add(wid_str)
            invalid_ids = [w for w in winner_ids if str(w) not in seen_winners]
            if invalid_ids:
                logger.warning(f"end_round {round_id}: ignoring non-member/duplicate winners {invalid_ids}")

            prize_per_winner = derash / len(valid_winner_ids) if valid_winner_ids else 0
            now = datetime.now(tz=timezone.utc)

            def _finish_user(user_ref, user_data, update):
                active_round_ids = [active_id for active_id in _active_round_ids(user_data) if active_id != round_id]
                update.update(_active_round_state(active_round_ids))
                update['updated_at'] = now
                transaction.update(user_ref, update)

            for wid in valid_winner_ids:
                user_ref = self.db.collection('users').document(str(wid))
                user_doc = transaction.get(user_ref)
                if user_doc.exists:
                    user_data = user_doc.to_dict()
                    _finish_user(user_ref, user_data, {
                        'play_wallet': user_data.get('play_wallet', 0) + prize_per_winner,
                        'total_games': int(user_data.get('total_games', 0) or 0) + 1,
                        'wins': user_data.get('wins', 0) + 1,
                    })

            for uid_str in data.get('players', {}):
                try:
                    uid_int = int(uid_str)
                except (TypeError, ValueError):
                    continue
                if uid_int not in valid_winner_ids:
                    user_ref = self.db.collection('users').document(uid_str)
                    user_doc = transaction.get(user_ref)
                    if user_doc.exists:
                        user_data = user_doc.to_dict()
                        _finish_user(user_ref, user_data, {
                            'total_games': int(user_data.get('total_games', 0) or 0) + 1,
                            'losses': user_data.get('losses', 0) + 1,
                        })

            stored_winner_name = str(data.get('winner_name') or '').strip()
            winner_names = [stored_winner_name] if stored_winner_name else []
            if not winner_names:
                for wid in valid_winner_ids:
                    user_ref = self.db.collection('users').document(str(wid))
                    user_doc = transaction.get(user_ref)
                    user_data = user_doc.to_dict() if user_doc.exists else {}
                    username = str(user_data.get('username') or '').strip()
                    winner_names.append(f"@{username.lstrip('@')}" if username else user_data.get('first_name', 'Player'))

            result = {
                'status': 'completed',
                'winners': valid_winner_ids,
                'winner_name': winner_names[0] if len(winner_names) == 1 else ', '.join(winner_names),
                'prize_per_winner': prize_per_winner,
                'admin_profit': admin_profit,
            }
            transaction.update(round_ref, {
                'status': 'completed',
                'winners': [str(w) for w in valid_winner_ids],
                'winner_name': winner_names[0] if len(winner_names) == 1 else ', '.join(winner_names),
                'prize_per_winner': prize_per_winner,
                'admin_profit': admin_profit,
                'payout_processed': True,
                'completed_at': now,
            })
            return result

        snapshot = self.rounds_ref.document(round_id).get()
        snapshot_players = snapshot.to_dict().get('players', {}) if snapshot.exists else {}
        lock_keys = [f"round:{round_id}"] + [
            f"user:{uid}" for uid in snapshot_players.keys()
        ]
        return run_idempotent(
            operation_key,
            'round_payout',
            _apply,
            lock_keys=lock_keys,
        )

    async def get_round(self, round_id: str) -> Optional[dict]:
        """Get round data by ID."""
        doc = self.rounds_ref.document(round_id).get()
        if doc.exists:
            return {'id': doc.id, **doc.to_dict()}
        return None

    async def get_recent_rounds(self, limit: int = 20) -> List[dict]:
        """Get recent rounds."""
        docs = (self.rounds_ref
                .order_by('created_at', direction='DESCENDING')
                .limit(limit)
                .get())
        return [{'id': doc.id, **doc.to_dict()} for doc in docs]
