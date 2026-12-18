"""Regression tests for duplicate deposit transaction/reference validation."""

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import gateway_client
import settlement


def make_id():
    counter = {"value": 0}

    def next_id(prefix="dep"):
        counter["value"] += 1
        return f"{prefix}-{counter['value']}"

    return next_id


class FakeSnapshot:
    def __init__(self, doc_id, data):
        self.id = doc_id
        self._data = dict(data)

    def to_dict(self):
        return dict(self._data)


class FakeQuery:
    def __init__(self, store, filters=None, limit_n=None):
        self.store = store
        self.filters = list(filters or [])
        self.limit_n = limit_n

    def where(self, field, op, value):
        return FakeQuery(self.store, self.filters + [(field, op, value)], self.limit_n)

    def limit(self, n):
        return FakeQuery(self.store, self.filters, n)

    def get(self):
        results = []
        for doc_id, data in self.store.items():
            if all(op == "==" and data.get(field) == value for field, op, value in self.filters):
                results.append(FakeSnapshot(doc_id, data))
        if self.limit_n is not None:
            results = results[: self.limit_n]
        return results


class FakeDocumentRef:
    def __init__(self, store, doc_id):
        self.store = store
        self.id = doc_id

    def set(self, data, merge=False):
        if merge and self.id in self.store:
            self.store[self.id].update(data)
        else:
            self.store[self.id] = dict(data)


class FakeCollection(FakeQuery):
    def document(self, doc_id=None):
        return FakeDocumentRef(self.store, doc_id or make_id())


class FakeDB:
    def __init__(self):
        self.collections = {"deposits": {}}
        self._next_id = make_id()

    def collection(self, name):
        store = self.collections.setdefault(name, {})
        query = FakeCollection(store)
        query.document = lambda doc_id=None: FakeDocumentRef(store, doc_id or self._next_id())
        return query


class FakeTransaction:
    def query(self, query):
        return query

    def set(self, ref, data):
        ref.set(data)


def run_tests():
    original_run_idempotent = settlement.firestore_db.run_idempotent
    records = {}

    def fake_run_idempotent(operation_key, operation, callback, **kwargs):
        # Mirrors production: a replay of the same operation key returns the
        # first stored result without re-running the callback.
        if operation_key in records:
            return records[operation_key]
        result = callback(FakeTransaction())
        records[operation_key] = result
        return result

    try:
        settlement.firestore_db.run_idempotent = fake_run_idempotent
        assert settlement.normalize_transaction_id("  tx 12-ab ") == "TX12-AB"

        db = FakeDB()
        data = {
            "userId": "42",
            "amount": 100,
            "transactionId": "  tx-12345 ",
            "paymentMethod": "telebirr",
        }
        first = settlement.create_deposit(db, data)
        assert first["ok"] is True, first
        assert "attempt_id" not in first
        stored_id = first["deposit_id"]
        stored = db.collections["deposits"][stored_id]
        assert stored["transactionId"] == "tx-12345"
        assert stored["transactionIdNormalized"] == "TX-12345"
        assert len(db.collections["deposits"]) == 1

        # Exact repeated submission is declined even though run_idempotent has
        # a stored successful result for that transaction key.
        second = settlement.create_deposit(db, {**data, "userId": "99"})
        assert second["ok"] is False and second["error"] == "duplicate_txn", second
        assert len(db.collections["deposits"]) == 1

        # Different casing/spacing still identifies the same transaction.
        variant = settlement.create_deposit(db, {**data, "transactionId": "TX - 12345"})
        assert variant["ok"] is False and variant["error"] == "duplicate_txn", variant
        assert len(db.collections["deposits"]) == 1

        duplicate = settlement.find_duplicate_deposit(db, "tx-12345")
        assert duplicate is not None and duplicate.id == stored_id

        # Legacy deposits saved without transactionIdNormalized are still found.
        legacy_db = FakeDB()
        legacy_db.collections["deposits"]["legacy-1"] = {
            "userId": "7",
            "amount": 50,
            "transactionId": "legacy-abc",
            "status": "approved",
        }
        legacy_dup = settlement.find_duplicate_deposit(legacy_db, " legacy-abc ")
        assert legacy_dup is not None and legacy_dup.id == "legacy-1"
        legacy_attempt = settlement.create_deposit(
            legacy_db,
            {"userId": "8", "amount": 75, "transactionId": "legacy-abc"},
        )
        assert legacy_attempt["ok"] is False and legacy_attempt["error"] == "duplicate_txn", legacy_attempt
        assert list(legacy_db.collections["deposits"]) == ["legacy-1"]

        assert settlement.create_deposit(db, {**data, "transactionId": "ab"})["error"] == "invalid_transaction_id"
        assert settlement.create_deposit(db, {**data, "transactionId": "new-ref", "amount": 5})["error"] == "invalid_amount"
    finally:
        settlement.firestore_db.run_idempotent = original_run_idempotent

    # Gateway client receives HTTP 400 duplicate_transaction from the internal
    # deposit endpoint and must return a structured duplicate error for the bot.
    original_request = gateway_client._request_with_retry

    class DuplicateResponse:
        status_code = 400
        text = '{"detail":"duplicate_transaction"}'

        def json(self):
            return {"detail": "duplicate_transaction"}

    try:
        gateway_client._request_with_retry = lambda *args, **kwargs: DuplicateResponse()
        client = gateway_client.GatewayClient(gateway_url="https://gateway.test", api_key="test-key")
        result = client.create_deposit({"transactionId": "TX-123", "amount": 100, "userId": "1"})
        assert result == {"ok": False, "error": "duplicate_txn"}, result
    finally:
        gateway_client._request_with_retry = original_request


run_tests()
print("PASS: duplicate deposit transaction validation declines repeat submissions")
