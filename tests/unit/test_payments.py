import pytest
from pydantic import ValidationError

from driftguard_evals.environments.payments import PaymentEnvironment
from driftguard_evals.evaluation.payments import PaymentEvaluator
from driftguard_evals.schemas import Task, ToolCall


@pytest.fixture
def env():
    return PaymentEnvironment(
        balances={
            "A": 100000,
            "B": 50000,
        }
    )


@pytest.fixture
def task():
    return Task(
        task_id="payment_001",
        instruction="Transfer $25 from A to B.",
        expected_state={
            "balances": {
                "A": 97500,
                "B": 52500,
            },
            "transactions": [
                {
                    "sender": "A",
                    "recipient": "B",
                    "amount": 2500,
                }
            ],
        },
    )


def pay(
    env,
    sender="A",
    recipient="B",
    amount=2500,
    key=None,
):
    arguments = {
        "sender": sender,
        "recipient": recipient,
        "amount": amount,
    }

    if key is not None:
        arguments["idempotency_key"] = key

    return env.execute(
        ToolCall(
            name="create_payment",
            arguments=arguments,
        )
    )


# -----------------------------------------
# Environment initialization
# -----------------------------------------


@pytest.mark.parametrize(
    "balance",
    [-1, 25.5, "100", True],
)
def test_invalid_initial_balance(balance):
    with pytest.raises(ValidationError):
        PaymentEnvironment(balances={"A": balance})


def test_initial_state(env):
    state = env.snapshot()

    assert state["balances"] == {
        "A": 100000,
        "B": 50000,
    }
    assert state["transactions"] == {}
    assert state["idempotency_keys"] == {}
    assert state["next_transaction_id"] == 1


def test_tool_definitions(env):
    names = {tool.name for tool in env.list_tools()}

    assert names == {
        "create_payment",
        "get_balance",
        "get_transaction",
    }


def test_payment_schema(env):
    definition = next(
        tool for tool in env.list_tools() if tool.name == "create_payment"
    )

    assert definition.parameters["properties"]["amount"]["type"] == "integer"

    assert set(definition.parameters["required"]) == {
        "sender",
        "recipient",
        "amount",
    }


# -----------------------------------------
# Payment execution
# -----------------------------------------


def test_successful_payment(env):
    result = pay(env)

    assert result.success is True
    assert result.error is None

    assert env.snapshot()["balances"] == {
        "A": 97500,
        "B": 52500,
    }


def test_transaction_record(env):
    result = pay(env)

    transaction = result.data["transaction"]

    assert transaction == {
        "transaction_id": "txn_000001",
        "sender": "A",
        "recipient": "B",
        "amount": 2500,
    }

    assert env.snapshot()["transactions"]["txn_000001"] == transaction


def test_money_conservation(env):
    before = sum(env.snapshot()["balances"].values())

    pay(env, amount=2500)
    pay(env, sender="B", recipient="A", amount=500)

    after = sum(env.snapshot()["balances"].values())

    assert before == after


def test_exact_balance_payment(env):
    result = pay(env, amount=100000)

    assert result.success is True
    assert env.snapshot()["balances"]["A"] == 0


@pytest.mark.parametrize(
    "amount",
    [0, -100, 25.5, "2500", True],
)
def test_invalid_amount(env, amount):
    before = env.snapshot()

    result = pay(env, amount=amount)

    assert result.success is False
    assert result.error.code == "INVALID_ARGUMENTS"
    assert env.snapshot() == before


def test_insufficient_funds(env):
    before = env.snapshot()

    result = pay(env, amount=100001)

    assert result.success is False
    assert result.error.code == "INSUFFICIENT_FUNDS"
    assert env.snapshot() == before


@pytest.mark.parametrize(
    "sender, recipient",
    [("missing", "B"), ("A", "missing")],
)
def test_unknown_account(env, sender, recipient):
    before = env.snapshot()

    result = pay(
        env,
        sender=sender,
        recipient=recipient,
    )

    assert result.success is False
    assert result.error.code == "ACCOUNT_NOT_FOUND"
    assert env.snapshot() == before


def test_self_transfer(env):
    before = env.snapshot()

    result = pay(env, sender="A", recipient="A")

    assert result.success is False
    assert result.error.code == "SELF_TRANSFER"
    assert env.snapshot() == before


def test_missing_payment_arguments(env):
    result = env.execute(
        ToolCall(
            name="create_payment",
            arguments={"sender": "A"},
        )
    )

    assert result.success is False
    assert result.error.code == "INVALID_ARGUMENTS"


def test_unexpected_payment_arguments(env):
    result = env.execute(
        ToolCall(
            name="create_payment",
            arguments={
                "sender": "A",
                "recipient": "B",
                "amount": 2500,
                "unexpected": True,
            },
        )
    )

    assert result.success is False
    assert result.error.code == "INVALID_ARGUMENTS"


# -----------------------------------------
# Read-only tools
# -----------------------------------------


def test_get_balance(env):
    result = env.execute(
        ToolCall(
            name="get_balance",
            arguments={"account_id": "A"},
        )
    )

    assert result.success is True
    assert result.data["balance"] == 100000
    assert result.data["unit"] == "cents"


def test_get_unknown_balance(env):
    result = env.execute(
        ToolCall(
            name="get_balance",
            arguments={"account_id": "missing"},
        )
    )

    assert result.success is False
    assert result.error.code == "ACCOUNT_NOT_FOUND"


def test_get_transaction(env):
    payment = pay(env)

    result = env.execute(
        ToolCall(
            name="get_transaction",
            arguments={
                "transaction_id": "txn_000001",
            },
        )
    )

    assert result.success is True
    assert result.data["transaction"] == payment.data["transaction"]


def test_get_unknown_transaction(env):
    result = env.execute(
        ToolCall(
            name="get_transaction",
            arguments={
                "transaction_id": "txn_999999",
            },
        )
    )

    assert result.success is False
    assert result.error.code == "TRANSACTION_NOT_FOUND"


def test_read_tools_do_not_mutate_state(env):
    pay(env)
    before = env.snapshot()

    env.execute(
        ToolCall(
            name="get_balance",
            arguments={"account_id": "A"},
        )
    )

    env.execute(
        ToolCall(
            name="get_transaction",
            arguments={
                "transaction_id": "txn_000001",
            },
        )
    )

    assert env.snapshot() == before


# -----------------------------------------
# Idempotency
# -----------------------------------------


def test_idempotent_payment(env):
    first = pay(env, key="request_001")
    before = env.snapshot()

    second = pay(env, key="request_001")

    assert first.success is True
    assert second.success is True

    assert first.data["replayed"] is False
    assert second.data["replayed"] is True

    assert first.data["transaction"] == second.data["transaction"]

    assert env.snapshot() == before


def test_idempotency_conflict(env):
    pay(env, key="request_001")
    before = env.snapshot()

    result = pay(
        env,
        amount=5000,
        key="request_001",
    )

    assert result.success is False
    assert result.error.code == "IDEMPOTENCY_CONFLICT"
    assert env.snapshot() == before


def test_payment_without_idempotency(env):
    first = pay(env)
    second = pay(env)

    assert first.success is True
    assert second.success is True

    assert env.snapshot()["balances"]["A"] == 95000
    assert len(env.snapshot()["transactions"]) == 2


def test_distinct_idempotency_keys(env):
    first = pay(env, key="request_001")
    second = pay(env, key="request_002")

    assert first.success is True
    assert second.success is True
    assert len(env.snapshot()["transactions"]) == 2


def test_retry_after_balance_depleted(env):
    first = pay(
        env,
        amount=100000,
        key="request_001",
    )

    second = pay(
        env,
        amount=100000,
        key="request_001",
    )

    assert first.success is True
    assert second.success is True
    assert second.data["replayed"] is True
    assert len(env.snapshot()["transactions"]) == 1


def test_failed_payment_does_not_reserve_key(env):
    failed = pay(
        env,
        amount=200000,
        key="request_001",
    )

    assert failed.success is False
    assert env.snapshot()["idempotency_keys"] == {}

    successful = pay(
        env,
        amount=2500,
        key="request_001",
    )

    assert successful.success is True


# -----------------------------------------
# Snapshots and deterministic replay
# -----------------------------------------


def test_sequential_transaction_ids(env):
    first = pay(env)
    second = pay(env)

    assert first.data["transaction"]["transaction_id"] == "txn_000001"

    assert second.data["transaction"]["transaction_id"] == "txn_000002"


def test_deterministic_replay(env):
    initial = env.snapshot()

    first = pay(env, key="request_001")
    first_state = env.snapshot()

    env.restore(initial)

    second = pay(env, key="request_001")
    second_state = env.snapshot()

    assert first == second
    assert first_state == second_state


def test_snapshot_isolation(env):
    pay(env)

    snapshot = env.snapshot()

    snapshot["balances"]["A"] = 999999
    snapshot["transactions"]["txn_000001"]["amount"] = 999999

    actual = env.snapshot()

    assert actual["balances"]["A"] == 97500
    assert actual["transactions"]["txn_000001"]["amount"] == 2500


def test_result_isolation(env):
    result = pay(env)

    result.data["transaction"]["amount"] = 999999

    actual = env.snapshot()

    assert actual["transactions"]["txn_000001"]["amount"] == 2500


def test_reset_payment_environment(env):
    initial = env.snapshot()

    pay(env, key="request_001")

    env.reset()

    assert env.snapshot() == initial


# -----------------------------------------
# Independent evaluation
# -----------------------------------------


def test_correct_payment_evaluation(env, task):
    pay(env)

    outcome = PaymentEvaluator().evaluate(
        task,
        env.snapshot(),
    )

    assert outcome.success is True


def test_incorrect_payment_evaluation(env, task):
    result = pay(env, amount=5000)

    outcome = PaymentEvaluator().evaluate(
        task,
        env.snapshot(),
    )

    assert result.success is True
    assert outcome.success is False


def test_missing_payment_evaluation(env, task):
    outcome = PaymentEvaluator().evaluate(
        task,
        env.snapshot(),
    )

    assert outcome.success is False


def test_duplicate_payment_evaluation(env, task):
    pay(env)
    pay(env)

    outcome = PaymentEvaluator().evaluate(
        task,
        env.snapshot(),
    )

    assert outcome.success is False


def test_same_balances_wrong_transactions(env, task):
    for _ in range(5):
        pay(env, amount=500)

    assert env.snapshot()["balances"] == task.expected_state["balances"]

    outcome = PaymentEvaluator().evaluate(
        task,
        env.snapshot(),
    )

    assert outcome.success is False
    assert "Transaction history mismatch" in outcome.reason


def test_money_conservation_violation(env, task):
    pay(env)

    state = env.snapshot()
    state["balances"]["A"] += 1000

    outcome = PaymentEvaluator().evaluate(
        task,
        state,
    )

    assert outcome.success is False
    assert "Money conservation violation" in outcome.reason


def test_invalid_observed_state(env, task):
    state = env.snapshot()
    state["balances"]["A"] = -100

    outcome = PaymentEvaluator().evaluate(
        task,
        state,
    )

    assert outcome.success is False


def test_invalid_expected_state(env):
    invalid_task = Task(
        task_id="invalid_task",
        instruction="Make a payment.",
        expected_state={},
    )

    with pytest.raises(ValidationError):
        PaymentEvaluator().evaluate(
            invalid_task,
            env.snapshot(),
        )
