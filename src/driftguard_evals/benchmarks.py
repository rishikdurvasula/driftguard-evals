"""Validated payment benchmark manifests for deterministic simulator checks."""

from pathlib import Path
from typing import Annotated

from pydantic import Field, model_validator

from driftguard_evals.environments.payments import (
    NonNegativeCents,
    PaymentBehaviorProfile,
)
from driftguard_evals.evaluation.payments import ExpectedPaymentState
from driftguard_evals.schemas import DriftGuardModel, NonEmptyStr, ToolCall


class PaymentBenchmarkStep(DriftGuardModel):
    call: ToolCall
    error_code: NonEmptyStr | None = None


class PaymentBenchmarkRun(DriftGuardModel):
    steps: Annotated[tuple[PaymentBenchmarkStep, ...], Field(min_length=1)]
    expected_state: ExpectedPaymentState


class PaymentBenchmarkScenario(DriftGuardModel):
    scenario_id: NonEmptyStr
    instruction: NonEmptyStr
    starting_balances: dict[NonEmptyStr, NonNegativeCents]
    drifted_profile: PaymentBehaviorProfile
    baseline: PaymentBenchmarkRun
    stale_expected_state: ExpectedPaymentState
    stale_error_codes: tuple[NonEmptyStr | None, ...]
    corrected: PaymentBenchmarkRun

    @model_validator(mode="after")
    def validate_stale_expectations(self) -> "PaymentBenchmarkScenario":
        if len(self.stale_error_codes) != len(self.baseline.steps):
            raise ValueError("Provide one stale error expectation per baseline step.")
        if set(self.starting_balances) != set(self.baseline.expected_state.balances):
            raise ValueError("Starting and expected baseline account IDs must match.")
        return self


def load_payment_benchmark(path: Path) -> PaymentBenchmarkScenario:
    """Load a single checked-in JSON scenario from disk."""
    return PaymentBenchmarkScenario.model_validate_json(path.read_bytes())
