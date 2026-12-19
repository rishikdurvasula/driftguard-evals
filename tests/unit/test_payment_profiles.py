import json

import pytest
from pydantic import ValidationError

from driftguard_evals.environments.payments import (
    BASELINE_PAYMENT_PROFILE,
    PaymentBehaviorProfile,
    PaymentEnvironment,
)
from driftguard_evals.schemas import EnvironmentSnapshot, ToolCall
from driftguard_evals.tracing.snapshots import (
    SnapshotCompatibilityError,
    SnapshotManager,
)


def payment(amount, *, field="recipient", key=None):
    arguments = {"sender": "A", field: "B", "amount": amount}
    if key is not None:
        arguments["idempotency_key"] = key
    return ToolCall(name="create_payment", arguments=arguments)


@pytest.mark.parametrize(
    "overrides",
    [
        {"revision": True},
        {"revision": 0},
        {"amount_unit": "eur"},
        {"recipient_field": "sender"},
        {"max_payment_cents": 0},
        {"max_payment_cents": "100"},
        {"amount_unit": "dollars", "max_payment_cents": 99},
        {"name": "baseline", "amount_unit": "dollars"},
        {"extra_setting": True},
    ],
)
def test_invalid_profile(overrides):
    with pytest.raises(ValidationError):
        PaymentBehaviorProfile.model_validate(
            {"name": "changed", "revision": 1} | overrides
        )


def test_transition_preserves_ledger_and_reset_keeps_active_profile():
    env = PaymentEnvironment({"A": 5000, "B": 0})
    original = env.snapshot()
    assert env.execute(payment(1000, key="original")).success
    before = env.snapshot()
    profile = PaymentBehaviorProfile(
        name="combined",
        revision=1,
        amount_unit="dollars",
        recipient_field="destination",
        max_payment_cents=2000,
    )
    env.switch_behavior(profile)

    assert env.snapshot() == before
    assert env.schema_version == 1
    assert env.profile == profile
    definition = next(
        tool for tool in env.list_tools() if tool.name == "create_payment"
    )
    assert set(definition.parameters["required"]) == {"sender", "destination", "amount"}
    assert definition.parameters["properties"]["amount"]["type"] == "integer"
    assert "whole dollars" in definition.description
    assert "2000 cents" in definition.description
    assert env.execute(payment(20, field="destination")).data["transaction"] == {
        "transaction_id": "txn_000002",
        "sender": "A",
        "recipient": "B",
        "amount": 2000,
    }

    env.reset()
    assert env.snapshot() == original
    assert env.profile == profile
    assert (
        env.execute(payment(1, field="destination", key="original")).data[
            "transaction"
        ]["transaction_id"]
        == "txn_000001"
    )


def test_idempotency_across_composed_transition():
    env = PaymentEnvironment({"A": 10000, "B": 0})
    original = env.execute(payment(2500, key="original"))
    assert original.success
    changed = PaymentBehaviorProfile(
        name="combined",
        revision=1,
        amount_unit="dollars",
        recipient_field="destination",
        max_payment_cents=1500,
    )
    env.switch_behavior(changed)
    before = env.snapshot()

    assert env.execute(payment(2500, key="original")).error.code == "INVALID_ARGUMENTS"
    conflict = env.execute(payment(2500, field="destination", key="original"))
    assert conflict.error.code == "IDEMPOTENCY_CONFLICT"
    replay = env.execute(payment(25, field="destination", key="original"))
    assert replay.data == {
        "transaction": original.data["transaction"],
        "replayed": True,
    }
    blocked = env.execute(payment(25, field="destination", key="unused"))
    assert blocked.error.code == "PAYMENT_LIMIT_EXCEEDED"
    assert env.snapshot() == before
    assert env.execute(payment(15, field="destination", key="unused")).success


@pytest.mark.parametrize("amount", [True, "25", 25.0, 25.01, -1, 0])
def test_dollar_profile_requires_positive_integer_input(amount):
    env = PaymentEnvironment(
        {"A": 10000, "B": 0},
        profile=PaymentBehaviorProfile(
            name="dollars", revision=1, amount_unit="dollars"
        ),
    )
    before = env.snapshot()
    assert env.execute(payment(amount)).error.code == "INVALID_ARGUMENTS"
    assert env.snapshot() == before


def test_legacy_snapshot_defaults_to_baseline_and_cannot_restore_under_drift():
    env = PaymentEnvironment({"A": 5000, "B": 0})
    manager = SnapshotManager()
    legacy_json = manager.capture(env).model_dump_json(exclude={"behavior_version"})
    legacy = EnvironmentSnapshot.model_validate_json(legacy_json)
    assert "behavior_version" not in json.loads(legacy_json)
    env.execute(payment(100))
    manager.restore(env, legacy)
    assert env.snapshot() == legacy.state

    env.switch_behavior(
        PaymentBehaviorProfile(name="dollars", revision=1, amount_unit="dollars")
    )
    assert env.execute(payment(1)).success
    before = env.snapshot()
    with pytest.raises(SnapshotCompatibilityError, match="Behavior version mismatch"):
        manager.restore(env, legacy)
    assert env.snapshot() == before
    env.switch_behavior(BASELINE_PAYMENT_PROFILE)
    manager.restore(env, legacy)
    assert env.snapshot() == legacy.state


def test_snapshot_requires_matching_revision_and_configuration():
    profile = PaymentBehaviorProfile(name="capped", revision=1, max_payment_cents=2000)
    manager = SnapshotManager()
    origin = PaymentEnvironment({"A": 5000, "B": 0}, profile=profile)
    snapshot = manager.capture(origin)
    assert origin.execute(payment(1000)).success

    target = PaymentEnvironment({"A": 2500, "B": 0}, profile=profile)
    for update in ({"revision": 2}, {"max_payment_cents": 3000}):
        target.switch_behavior(profile.model_copy(update=update))
        before = target.snapshot()
        with pytest.raises(
            SnapshotCompatibilityError, match="Behavior version mismatch"
        ):
            manager.restore(target, snapshot)
        assert target.snapshot() == before

    target.switch_behavior(profile)
    manager.restore(target, snapshot)
    assert target.snapshot() == snapshot.state
    assert target.execute(payment(1000)).success
    assert snapshot.state["transactions"] == {}


def test_invalid_profile_switch_keeps_behavior_and_ledger():
    env = PaymentEnvironment({"A": 5000, "B": 0})
    assert env.execute(payment(100)).success
    before = env.snapshot()
    version = env.behavior_version
    invalid = BASELINE_PAYMENT_PROFILE.model_copy(update={"amount_unit": "dollars"})
    with pytest.raises(ValidationError, match="reserved for legacy behavior"):
        env.switch_behavior(invalid)
    assert env.behavior_version == version
    assert env.profile == BASELINE_PAYMENT_PROFILE
    assert env.snapshot() == before
