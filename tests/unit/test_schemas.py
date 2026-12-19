import pytest
from pydantic import ValidationError

from driftguard_evals.schemas import (
    Outcome,
    Task,
    ToolCall,
    ToolError,
    ToolResult,
)


def test_valid_task():
    task = Task(
        task_id="task_001",
        instruction="Pay account B $25",
        expected_state={"amount": 25},
    )

    assert task.task_id == "task_001"
    assert task.expected_state["amount"] == 25


def test_missing_required_field():
    with pytest.raises(ValidationError):
        Task(
            task_id="task_001",
            instruction="Make a payment",
        )


@pytest.mark.parametrize("name", ["", "   ", 123])
def test_invalid_tool_name(name):
    with pytest.raises(ValidationError):
        ToolCall(name=name, arguments={})


def test_tool_name_whitespace():
    call = ToolCall(
        name="  create_payment  ",
        arguments={},
    )

    assert call.name == "create_payment"


def test_unexpected_field():
    with pytest.raises(ValidationError):
        ToolCall(
            name="create_payment",
            arguments={},
            unexpected=True,
        )


def test_frozen_model():
    call = ToolCall(
        name="create_payment",
        arguments={},
    )

    with pytest.raises(ValidationError):
        call.name = "delete_payment"


@pytest.mark.parametrize("value", ["true", 1, 0])
def test_strict_success_field(value):
    with pytest.raises(ValidationError):
        ToolResult(success=value)


def test_independent_default_dictionaries():
    first = ToolResult(success=True)
    second = ToolResult(success=True)

    assert first.data is not second.data


def test_successful_tool_result():
    result = ToolResult(
        success=True,
        data={"amount": 25},
    )

    assert result.success is True
    assert result.error is None


def test_failed_tool_result():
    result = ToolResult(
        success=False,
        error=ToolError(
            code="INVALID_AMOUNT",
            message="Amount must be positive.",
            details={"amount": -25},
        ),
    )

    assert result.success is False
    assert result.error.code == "INVALID_AMOUNT"
    assert result.error.retryable is False


def test_failed_result_requires_error():
    with pytest.raises(ValidationError):
        ToolResult(success=False)


def test_successful_result_cannot_have_error():
    with pytest.raises(ValidationError):
        ToolResult(
            success=True,
            error=ToolError(
                code="UNEXPECTED_ERROR",
                message="Unexpected failure.",
            ),
        )


def test_serialization_round_trip():
    original = ToolResult(
        success=False,
        error=ToolError(
            code="SCHEMA_MISMATCH",
            message="Missing required field.",
            details={"field": "sku"},
        ),
    )

    serialized = original.model_dump_json()
    restored = ToolResult.model_validate_json(serialized)

    assert restored == original


def test_non_json_payload_rejected():
    with pytest.raises(ValidationError):
        ToolCall(
            name="create_payment",
            arguments={"invalid": object()},
        )


def test_tool_success_does_not_imply_task_success():
    result = ToolResult(
        success=True,
        data={"amount": 2500},
    )

    outcome = Outcome(
        success=False,
        reason="Incorrect payment amount.",
        actual_state={"amount": 2500},
    )

    assert result.success is True
    assert outcome.success is False
