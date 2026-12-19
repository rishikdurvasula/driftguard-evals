import random
from uuid import UUID

import pytest

from driftguard_evals.environments.payments import PaymentEnvironment
from driftguard_evals.schemas import EnvironmentSnapshot, ToolCall
from driftguard_evals.tracing.snapshots import (
    SnapshotCompatibilityError,
    SnapshotIntegrityError,
    SnapshotManager,
    canonical_json,
    state_fingerprint,
)


@pytest.fixture
def env():
    return PaymentEnvironment(
        balances={
            "A": 100000,
            "B": 50000,
        }
    )


@pytest.fixture
def manager():
    return SnapshotManager()


def payment_call(
    amount=2500,
    sender="A",
    recipient="B",
    key=None,
):
    arguments = {
        "sender": sender,
        "recipient": recipient,
        "amount": amount,
    }

    if key is not None:
        arguments["idempotency_key"] = key

    return ToolCall(
        name="create_payment",
        arguments=arguments,
    )


# -----------------------------------------
# Serialization and fingerprinting
# -----------------------------------------


def test_canonical_json():
    state = {"B": 50000, "A": 100000}

    assert canonical_json(state) == ('{"A":100000,"B":50000}')


def test_canonical_json_nested_order():
    first = {
        "balances": {"A": 100, "B": 200},
        "transactions": {},
    }

    second = {
        "transactions": {},
        "balances": {"B": 200, "A": 100},
    }

    assert canonical_json(first) == canonical_json(second)


def test_fingerprint_determinism():
    state = {"balance": 1000}

    assert state_fingerprint(state) == state_fingerprint(state)


def test_fingerprint_length():
    fingerprint = state_fingerprint({"balance": 1000})

    assert len(fingerprint) == 64
    assert all(char in "0123456789abcdef" for char in fingerprint)


def test_fingerprint_changes_with_state():
    first = {"balance": 1000}
    second = {"balance": 999}

    assert state_fingerprint(first) != state_fingerprint(second)


def test_fingerprint_ignores_dictionary_order():
    first = {"A": 100, "B": 200}
    second = {"B": 200, "A": 100}

    assert state_fingerprint(first) == state_fingerprint(second)


def test_fingerprint_preserves_list_order():
    first = {"events": [1, 2, 3]}
    second = {"events": [3, 2, 1]}

    assert state_fingerprint(first) != state_fingerprint(second)


def test_nonfinite_values_rejected():
    with pytest.raises(ValueError):
        canonical_json({"value": float("nan")})


# -----------------------------------------
# Snapshot capture
# -----------------------------------------


def test_capture_snapshot(env, manager):
    snapshot = manager.capture(env)

    assert isinstance(snapshot, EnvironmentSnapshot)
    assert isinstance(snapshot.snapshot_id, UUID)
    assert snapshot.snapshot_id.version == 4

    assert snapshot.environment_type == "payments"
    assert snapshot.schema_version == 1
    assert snapshot.state == env.snapshot()

    assert snapshot.fingerprint == state_fingerprint(snapshot.state)


def test_unique_snapshot_ids(env, manager):
    first = manager.capture(env)
    second = manager.capture(env)

    assert first.snapshot_id != second.snapshot_id


def test_identical_states_share_fingerprint(env, manager):
    first = manager.capture(env)
    second = manager.capture(env)

    assert first.fingerprint == second.fingerprint


def test_capture_after_payment(env, manager):
    before = manager.capture(env)

    env.execute(payment_call())

    after = manager.capture(env)

    assert before.fingerprint != after.fingerprint
    assert after.state["balances"]["A"] == 97500


def test_snapshot_isolation(env, manager):
    snapshot = manager.capture(env)

    env.execute(payment_call())

    assert snapshot.state["balances"]["A"] == 100000
    assert snapshot.state["transactions"] == {}


def test_snapshot_mutation_does_not_affect_environment(
    env,
    manager,
):
    snapshot = manager.capture(env)

    snapshot.state["balances"]["A"] = 999999

    assert env.snapshot()["balances"]["A"] == 100000


def test_snapshot_serialization_roundtrip(env, manager):
    snapshot = manager.capture(env)

    serialized = snapshot.model_dump_json()

    restored = EnvironmentSnapshot.model_validate_json(serialized)

    assert restored == snapshot
    assert manager.verify(restored)


# -----------------------------------------
# Integrity verification
# -----------------------------------------


def test_valid_snapshot_integrity(env, manager):
    snapshot = manager.capture(env)

    assert manager.verify(snapshot) is True


def test_modified_snapshot_integrity(env, manager):
    snapshot = manager.capture(env)

    snapshot.state["balances"]["A"] += 100

    assert manager.verify(snapshot) is False


def test_nonserializable_snapshot_integrity(env, manager):
    snapshot = manager.capture(env)

    snapshot.state["invalid"] = object()

    assert manager.verify(snapshot) is False


def test_modified_fingerprint_rejected(env, manager):
    snapshot = manager.capture(env)

    modified = snapshot.model_copy(update={"fingerprint": "0" * 64})

    assert manager.verify(modified) is False


def test_corrupted_snapshot_restore_rejected(env, manager):
    snapshot = manager.capture(env)

    snapshot.state["balances"]["A"] = 999999

    before = env.snapshot()

    with pytest.raises(SnapshotIntegrityError):
        manager.restore(env, snapshot)

    assert env.snapshot() == before


# -----------------------------------------
# Compatibility verification
# -----------------------------------------


def test_environment_type_mismatch(env, manager):
    snapshot = manager.capture(env)

    incompatible = snapshot.model_copy(update={"environment_type": "inventory"})

    before = env.snapshot()

    with pytest.raises(SnapshotCompatibilityError):
        manager.restore(env, incompatible)

    assert env.snapshot() == before


def test_schema_version_mismatch(env, manager):
    snapshot = manager.capture(env)

    incompatible = snapshot.model_copy(update={"schema_version": 2})

    before = env.snapshot()

    with pytest.raises(SnapshotCompatibilityError):
        manager.restore(env, incompatible)

    assert env.snapshot() == before


# -----------------------------------------
# Restoration and replay
# -----------------------------------------


def test_restore_original_state(env, manager):
    initial = manager.capture(env)

    env.execute(payment_call())

    manager.restore(env, initial)

    assert env.snapshot() == initial.state


def test_restore_fingerprint(env, manager):
    initial = manager.capture(env)

    env.execute(payment_call())

    manager.restore(env, initial)

    restored = manager.capture(env)

    assert restored.fingerprint == initial.fingerprint


def test_restore_isolation(env, manager):
    snapshot = manager.capture(env)

    env.execute(payment_call())

    manager.restore(env, snapshot)

    snapshot.state["balances"]["A"] = 999999

    assert env.snapshot()["balances"]["A"] == 100000


def test_restore_transaction_counter(env, manager):
    initial = manager.capture(env)

    first = env.execute(payment_call())

    manager.restore(env, initial)

    second = env.execute(payment_call())

    assert first == second

    assert second.data["transaction"]["transaction_id"] == "txn_000001"


def test_restore_idempotency_records(env, manager):
    call = payment_call(key="request_001")

    env.execute(call)

    snapshot = manager.capture(env)

    env.execute(payment_call(key="request_002"))

    manager.restore(env, snapshot)

    before_retry = env.snapshot()

    result = env.execute(call)

    assert result.success is True
    assert result.data["replayed"] is True
    assert env.snapshot() == before_retry


def test_restore_removes_future_idempotency_keys(
    env,
    manager,
):
    initial = manager.capture(env)

    call = payment_call(key="request_001")

    env.execute(call)

    manager.restore(env, initial)

    result = env.execute(call)

    assert result.success is True
    assert result.data["replayed"] is False


def test_restore_mid_execution_snapshot(env, manager):
    env.execute(payment_call())

    midpoint = manager.capture(env)

    env.execute(payment_call())
    env.execute(payment_call())

    manager.restore(env, midpoint)

    assert len(env.snapshot()["transactions"]) == 1
    assert env.snapshot()["next_transaction_id"] == 2


def test_repeated_experiment_isolation(env, manager):
    initial = manager.capture(env)

    fingerprints = []
    results = []

    for _ in range(5):
        manager.restore(env, initial)

        result = env.execute(payment_call(key="request_001"))

        results.append(result)

        fingerprints.append(manager.capture(env).fingerprint)

    assert len(set(fingerprints)) == 1

    assert all(result == results[0] for result in results)


def test_restore_across_compatible_instances(env, manager):
    env.execute(payment_call())

    snapshot = manager.capture(env)

    another_env = PaymentEnvironment(balances={"A": 100000, "B": 50000})

    manager.restore(another_env, snapshot)

    assert another_env.snapshot() == snapshot.state


# -----------------------------------------
# Seeded randomized testing
# -----------------------------------------


def generate_operations(
    seed: int,
    count: int,
) -> list[ToolCall]:
    """Generate reproducible payment operations."""

    rng = random.Random(seed)

    operations = []

    for _ in range(count):
        sender = rng.choice(["A", "B", "missing"])

        recipient = rng.choice(["A", "B", "missing"])

        amount = rng.choice(
            [
                rng.randint(1, 10000),
                0,
                -100,
                200000,
            ]
        )

        key = rng.choice(
            [
                None,
                "request_001",
                "request_002",
                "request_003",
            ]
        )

        operations.append(
            payment_call(
                amount=amount,
                sender=sender,
                recipient=recipient,
                key=key,
            )
        )

    return operations


def test_seeded_operation_generation():
    first = generate_operations(
        seed=42,
        count=100,
    )

    second = generate_operations(
        seed=42,
        count=100,
    )

    assert first == second


@pytest.mark.parametrize(
    "seed",
    [0, 1, 7, 42, 100],
)
def test_randomized_deterministic_replay(
    env,
    manager,
    seed,
):
    operations = generate_operations(
        seed=seed,
        count=100,
    )

    initial = manager.capture(env)

    # First execution.

    first_results = [env.execute(operation) for operation in operations]

    first_final = manager.capture(env)

    # Restore original state.

    manager.restore(env, initial)

    # Second execution.

    second_results = [env.execute(operation) for operation in operations]

    second_final = manager.capture(env)

    assert first_results == second_results

    assert first_final.state == second_final.state

    assert first_final.fingerprint == second_final.fingerprint


@pytest.mark.parametrize(
    "seed",
    [0, 1, 7, 42, 100],
)
def test_randomized_financial_invariants(
    env,
    manager,
    seed,
):
    operations = generate_operations(
        seed=seed,
        count=100,
    )

    initial = manager.capture(env)

    initial_total = sum(initial.state["balances"].values())

    for operation in operations:
        before = env.snapshot()

        result = env.execute(operation)

        after = env.snapshot()

        # Money must never be created or destroyed.

        assert sum(after["balances"].values()) == initial_total

        # No account may have a negative balance.

        assert all(balance >= 0 for balance in after["balances"].values())

        # Failed operations and idempotent retries must preserve state.

        if not result.success or result.data["replayed"]:
            assert after == before

        # New payments must create one transaction.

        else:
            assert len(after["transactions"]) == (len(before["transactions"]) + 1)

            assert after["next_transaction_id"] == (before["next_transaction_id"] + 1)

    # Restoration must reproduce the original state.

    manager.restore(env, initial)

    assert env.snapshot() == initial.state

    assert manager.capture(env).fingerprint == initial.fingerprint


@pytest.mark.parametrize(
    "seed",
    [7, 42, 100],
)
def test_randomized_midpoint_restoration(
    env,
    manager,
    seed,
):
    operations = generate_operations(
        seed=seed,
        count=100,
    )

    prefix = operations[:50]
    suffix = operations[50:]

    # Execute the first half.

    for operation in prefix:
        env.execute(operation)

    midpoint = manager.capture(env)

    # Execute the remaining operations.

    first_results = [env.execute(operation) for operation in suffix]

    first_final = manager.capture(env)

    # Restore a noninitial snapshot.

    manager.restore(env, midpoint)

    second_results = [env.execute(operation) for operation in suffix]

    second_final = manager.capture(env)

    assert first_results == second_results

    assert first_final.state == second_final.state

    assert first_final.fingerprint == second_final.fingerprint
