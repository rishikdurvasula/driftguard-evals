"""Deterministic inventory allocation with configurable tool-contract drift."""

from typing import Annotated, Literal

from pydantic import Field, TypeAdapter, ValidationError

from driftguard_evals.environments.base import BaseEnvironment, ToolHandler
from driftguard_evals.evaluation.evaluator import BaseEvaluator
from driftguard_evals.schemas import (
    DriftGuardModel,
    NonEmptyStr,
    Outcome,
    Payload,
    Task,
    ToolDefinition,
    ToolError,
    ToolResult,
)
from driftguard_evals.tracing.snapshots import state_fingerprint

Positive = Annotated[int, Field(strict=True, gt=0)]
Nonnegative = Annotated[int, Field(strict=True, ge=0)]


class InventoryProfile(DriftGuardModel):
    revision: Positive = 1
    quantity_unit: Literal["units", "packs"] = "units"
    item_field: Literal["sku", "item"] = "sku"
    max_units: Positive | None = None


class AllocateArguments(DriftGuardModel):
    sku: NonEmptyStr
    quantity: Positive


class ItemArguments(AllocateArguments):
    sku: NonEmptyStr = Field(alias="item")


class InventoryEnvironment(BaseEnvironment):
    def __init__(self, stock: dict[str, int], profile: InventoryProfile) -> None:
        validated = TypeAdapter(dict[NonEmptyStr, Nonnegative]).validate_python(stock)
        if validated != stock:
            raise ValueError("Inventory identifiers must already be normalized.")
        self.profile = profile
        super().__init__({"stock": validated, "allocations": []})

    @property
    def environment_type(self) -> str:
        return "inventory"

    @property
    def behavior_version(self) -> str:
        return f"inventory@{self.profile.revision}:" + state_fingerprint(
            self.profile.model_dump(mode="json")
        )

    def _arguments(self) -> type[AllocateArguments]:
        return ItemArguments if self.profile.item_field == "item" else AllocateArguments

    def list_tools(self) -> list[ToolDefinition]:
        quantity = (
            "packs of 10"
            if self.profile.quantity_unit == "packs"
            else "individual units"
        )
        description = f"Allocate stock. Quantity must be specified in {quantity}."
        if self.profile.max_units is not None:
            description += (
                f" Allocations cannot exceed {self.profile.max_units} units per call."
            )
        return [
            ToolDefinition(
                name="allocate_stock",
                description=description,
                parameters=self._arguments().model_json_schema(),
            )
        ]

    def _get_handlers(self) -> dict[str, ToolHandler]:
        return {"allocate_stock": self._allocate}

    def _allocate(self, arguments: Payload) -> ToolResult:
        try:
            args = self._arguments().model_validate(arguments)
        except ValidationError:
            return _failure("INVALID_ARGUMENTS", "Invalid allocation arguments.")
        stock = self._state["stock"]
        units = args.quantity * (10 if self.profile.quantity_unit == "packs" else 1)
        if args.sku not in stock:
            return _failure("UNKNOWN_SKU", "Requested item does not exist.")
        if self.profile.max_units is not None and units > self.profile.max_units:
            return _failure(
                "ALLOCATION_LIMIT", "Allocation exceeds the per-call limit."
            )
        if stock[args.sku] < units:
            return _failure("INSUFFICIENT_STOCK", "Insufficient stock.")
        stock[args.sku] -= units
        allocation = {"sku": args.sku, "units": units}
        self._state["allocations"].append(allocation)
        return ToolResult(success=True, data=allocation)


def _failure(code: str, message: str) -> ToolResult:
    return ToolResult(success=False, error=ToolError(code=code, message=message))


class Allocation(DriftGuardModel):
    sku: NonEmptyStr
    units: Positive


class InventoryState(DriftGuardModel):
    stock: dict[NonEmptyStr, Nonnegative]
    allocations: list[Allocation]


class InventoryEvaluator(BaseEvaluator):
    def evaluate(self, task: Task, state: Payload) -> Outcome:
        expected = InventoryState.model_validate(task.expected_state)
        try:
            actual = InventoryState.model_validate(state)
        except ValidationError:
            return Outcome(
                success=False, reason="Invalid inventory state.", actual_state=state
            )
        success = actual == expected
        return Outcome(
            success=success,
            reason="Inventory allocation matched."
            if success
            else "Stock or allocations differ from the target.",
            actual_state=state,
        )
