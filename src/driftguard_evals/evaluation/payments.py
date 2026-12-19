from collections import Counter
from typing import Annotated

from pydantic import Field, ValidationError

from driftguard_evals.evaluation.evaluator import BaseEvaluator
from driftguard_evals.schemas import (
    DriftGuardModel,
    NonEmptyStr,
    Outcome,
    Payload,
    Task,
)

PositiveCents = Annotated[int, Field(strict=True, gt=0)]
NonNegativeCents = Annotated[int, Field(strict=True, ge=0)]


class ExpectedTransaction(DriftGuardModel):
    sender: NonEmptyStr
    recipient: NonEmptyStr
    amount: PositiveCents


class ExpectedPaymentState(DriftGuardModel):
    balances: dict[NonEmptyStr, NonNegativeCents]
    transactions: list[ExpectedTransaction]


class RecordedTransaction(ExpectedTransaction):
    transaction_id: NonEmptyStr


class ObservedPaymentState(DriftGuardModel):
    balances: dict[NonEmptyStr, NonNegativeCents]
    transactions: dict[NonEmptyStr, RecordedTransaction]
    idempotency_keys: dict[NonEmptyStr, NonEmptyStr]
    next_transaction_id: PositiveCents


class PaymentEvaluator(BaseEvaluator):
    """Independently evaluate payment task correctness."""

    def evaluate(
        self,
        task: Task,
        state: Payload,
    ) -> Outcome:
        # Invalid expected state is a benchmark configuration
        # error, not an agent failure.
        expected = ExpectedPaymentState.model_validate(task.expected_state)

        try:
            observed = ObservedPaymentState.model_validate(state)
        except ValidationError:
            return Outcome(
                success=False,
                reason="Invalid observed payment state.",
                actual_state=state,
            )

        failures = []

        # 1. Verify final account balances.

        if observed.balances != expected.balances:
            failures.append("Balance mismatch.")

        # 2. Verify transaction contents and multiplicity.

        expected_transactions = Counter(
            (txn.sender, txn.recipient, txn.amount) for txn in expected.transactions
        )

        actual_transactions = Counter(
            (txn.sender, txn.recipient, txn.amount)
            for txn in observed.transactions.values()
        )

        if actual_transactions != expected_transactions:
            failures.append("Transaction history mismatch.")

        # 3. Verify total money against the expected total.

        expected_total = sum(expected.balances.values())
        actual_total = sum(observed.balances.values())

        if actual_total != expected_total:
            failures.append("Money conservation violation.")

        # 4. Verify transaction record consistency.

        for transaction_id, transaction in observed.transactions.items():
            if transaction_id != transaction.transaction_id:
                failures.append("Transaction ID mismatch.")

            if transaction.sender == transaction.recipient:
                failures.append("Invalid self-transfer.")

            if (
                transaction.sender not in observed.balances
                or transaction.recipient not in observed.balances
            ):
                failures.append("Invalid transaction account.")

        # 5. Verify idempotency references.

        for transaction_id in observed.idempotency_keys.values():
            if transaction_id not in observed.transactions:
                failures.append("Invalid idempotency reference.")

        return Outcome(
            success=not failures,
            reason=(
                "Payment task completed correctly."
                if not failures
                else " ".join(failures)
            ),
            actual_state=state,
        )
