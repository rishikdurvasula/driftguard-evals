import json
from hashlib import sha256
from typing import Annotated, Literal

from pydantic import Field, TypeAdapter, ValidationError, model_validator

from driftguard_evals.environments.base import BaseEnvironment, ToolHandler
from driftguard_evals.schemas import (
    DriftGuardModel,
    NonEmptyStr,
    Payload,
    SchemaVersion,
    ToolDefinition,
    ToolError,
    ToolResult,
)

PositiveCents = Annotated[int, Field(strict=True, gt=0)]
NonNegativeCents = Annotated[int, Field(strict=True, ge=0)]


class PaymentBehaviorProfile(DriftGuardModel):
    """Versioned settings for the payment tool boundary and business rules."""

    name: NonEmptyStr
    revision: SchemaVersion
    amount_unit: Literal["cents", "dollars"] = "cents"
    recipient_field: Literal["recipient", "destination"] = "recipient"
    max_payment_cents: PositiveCents | None = None

    @model_validator(mode="after")
    def validate_composition(self) -> "PaymentBehaviorProfile":
        if (
            self.name == "baseline"
            and self.revision == 1
            and (
                self.amount_unit != "cents"
                or self.recipient_field != "recipient"
                or self.max_payment_cents is not None
            )
        ):
            raise ValueError("baseline revision 1 is reserved for legacy behavior.")
        if self.amount_unit == "dollars" and (
            self.max_payment_cents is not None and self.max_payment_cents < 100
        ):
            raise ValueError("A whole-dollar profile must allow at least one dollar.")
        return self


BASELINE_PAYMENT_PROFILE = PaymentBehaviorProfile(name="baseline", revision=1)


# -----------------------------------------
# Tool-specific argument models
# -----------------------------------------


class CreatePaymentArguments(DriftGuardModel):
    sender: NonEmptyStr
    recipient: NonEmptyStr
    amount: PositiveCents
    idempotency_key: NonEmptyStr | None = None


class DestinationPaymentArguments(CreatePaymentArguments):
    recipient: NonEmptyStr = Field(alias="destination")


class GetBalanceArguments(DriftGuardModel):
    account_id: NonEmptyStr


class GetTransactionArguments(DriftGuardModel):
    transaction_id: NonEmptyStr


# -----------------------------------------
# Payment environment
# -----------------------------------------


class PaymentEnvironment(BaseEnvironment):
    """Deterministic, in-memory payment simulation."""

    def __init__(
        self,
        balances: dict[str, int],
        *,
        profile: PaymentBehaviorProfile = BASELINE_PAYMENT_PROFILE,
    ) -> None:
        validated_balances = TypeAdapter(
            dict[NonEmptyStr, NonNegativeCents]
        ).validate_python(balances)

        if set(validated_balances) != set(balances):
            raise ValueError("Account IDs must not require normalization.")

        initial_state = {
            "balances": validated_balances,
            "transactions": {},
            "idempotency_keys": {},
            "next_transaction_id": 1,
        }

        super().__init__(initial_state)
        self.switch_behavior(profile)

    @property
    def environment_type(self) -> str:
        return "payments"

    @property
    def profile(self) -> PaymentBehaviorProfile:
        return self._profile

    @property
    def behavior_version(self) -> str:
        return self._behavior_version

    def switch_behavior(self, profile: PaymentBehaviorProfile) -> None:
        """Activate a profile without altering live or reset state."""
        profile = PaymentBehaviorProfile.model_validate(profile.model_dump())
        if profile == BASELINE_PAYMENT_PROFILE:
            version = super().behavior_version
        else:
            serialized = json.dumps(
                profile.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
            )
            digest = sha256(serialized.encode("utf-8")).hexdigest()
            version = f"{profile.name}@{profile.revision}:{digest}"
        self._profile = profile
        self._behavior_version = version

    def _payment_argument_model(self) -> type[CreatePaymentArguments]:
        if self.profile.recipient_field == "destination":
            return DestinationPaymentArguments
        return CreatePaymentArguments

    # -----------------------------------------
    # Tool discovery and dispatch
    # -----------------------------------------

    def list_tools(self) -> list[ToolDefinition]:
        unit = (
            "whole dollars"
            if self.profile.amount_unit == "dollars"
            else "integer cents"
        )
        description = (
            f"Transfer money between accounts. Amount must be specified in {unit}."
        )
        limit = self.profile.max_payment_cents
        if limit is not None:
            description += f" New payments cannot exceed {limit} cents per transfer."
        return [
            ToolDefinition(
                name="create_payment",
                description=description,
                parameters=self._payment_argument_model().model_json_schema(),
            ),
            ToolDefinition(
                name="get_balance",
                description=("Retrieve an account's balance in cents."),
                parameters=(GetBalanceArguments.model_json_schema()),
            ),
            ToolDefinition(
                name="get_transaction",
                description="Retrieve a completed transaction.",
                parameters=(GetTransactionArguments.model_json_schema()),
            ),
        ]

    def _get_handlers(self) -> dict[str, ToolHandler]:
        return {
            "create_payment": self._create_payment,
            "get_balance": self._get_balance,
            "get_transaction": self._get_transaction,
        }

    # -----------------------------------------
    # Structured errors
    # -----------------------------------------

    @staticmethod
    def _failure(
        code: str,
        message: str,
        details: Payload | None = None,
    ) -> ToolResult:
        return ToolResult(
            success=False,
            error=ToolError(
                code=code,
                message=message,
                retryable=False,
                details=details or {},
            ),
        )

    # -----------------------------------------
    # Create payment
    # -----------------------------------------

    def _create_payment(
        self,
        arguments: Payload,
    ) -> ToolResult:
        try:
            args = self._payment_argument_model().model_validate(arguments)
        except ValidationError as exc:
            return self._failure(
                code="INVALID_ARGUMENTS",
                message="Invalid payment arguments.",
                details={"validation_error": str(exc)},
            )

        balances = self._state["balances"]
        transactions = self._state["transactions"]
        idempotency_keys = self._state["idempotency_keys"]

        recipient = args.recipient
        amount_cents = (
            args.amount * 100 if self.profile.amount_unit == "dollars" else args.amount
        )
        request = {
            "sender": args.sender,
            "recipient": recipient,
            "amount": amount_cents,
        }

        # 1. Check for a previously completed request.

        key = args.idempotency_key

        if key is not None and key in idempotency_keys:
            transaction_id = idempotency_keys[key]
            existing = transactions[transaction_id]

            original_request = {
                "sender": existing["sender"],
                "recipient": existing["recipient"],
                "amount": existing["amount"],
            }

            if original_request != request:
                return self._failure(
                    code="IDEMPOTENCY_CONFLICT",
                    message=(
                        "Idempotency key was already used "
                        "with different payment arguments."
                    ),
                    details={"idempotency_key": key},
                )

            return ToolResult(
                success=True,
                data={
                    "transaction": existing,
                    "replayed": True,
                },
            )

        # 2. Validate business rules before mutation.

        if args.sender == recipient:
            return self._failure(
                code="SELF_TRANSFER",
                message="Sender and recipient must differ.",
            )

        for account_id in (args.sender, recipient):
            if account_id not in balances:
                return self._failure(
                    code="ACCOUNT_NOT_FOUND",
                    message=f"Account {account_id} does not exist.",
                    details={"account_id": account_id},
                )

        limit = self.profile.max_payment_cents
        if limit is not None and amount_cents > limit:
            return self._failure(
                code="PAYMENT_LIMIT_EXCEEDED",
                message="Payment exceeds the per-transfer limit.",
                details={"limit_cents": limit, "requested_cents": amount_cents},
            )

        if balances[args.sender] < amount_cents:
            return self._failure(
                code="INSUFFICIENT_FUNDS",
                message="Sender has insufficient funds.",
                details={
                    "available": balances[args.sender],
                    "requested": amount_cents,
                },
            )

        # 3. Prepare the transaction.

        counter = self._state["next_transaction_id"]
        transaction_id = f"txn_{counter:06d}"

        transaction = {
            "transaction_id": transaction_id,
            **request,
        }

        sender_balance = balances[args.sender] - amount_cents

        recipient_balance = balances[recipient] + amount_cents

        result = ToolResult(
            success=True,
            data={
                "transaction": transaction,
                "replayed": False,
            },
        )

        # 4. Commit the validated state changes.

        balances[args.sender] = sender_balance
        balances[recipient] = recipient_balance

        transactions[transaction_id] = transaction

        if key is not None:
            idempotency_keys[key] = transaction_id

        self._state["next_transaction_id"] = counter + 1

        return result

    # -----------------------------------------
    # Get balance
    # -----------------------------------------

    def _get_balance(
        self,
        arguments: Payload,
    ) -> ToolResult:
        try:
            args = GetBalanceArguments.model_validate(arguments)
        except ValidationError as exc:
            return self._failure(
                code="INVALID_ARGUMENTS",
                message="Invalid balance arguments.",
                details={"validation_error": str(exc)},
            )

        balances = self._state["balances"]

        if args.account_id not in balances:
            return self._failure(
                code="ACCOUNT_NOT_FOUND",
                message="Account does not exist.",
                details={"account_id": args.account_id},
            )

        return ToolResult(
            success=True,
            data={
                "account_id": args.account_id,
                "balance": balances[args.account_id],
                "currency": "USD",
                "unit": "cents",
            },
        )

    # -----------------------------------------
    # Get transaction
    # -----------------------------------------

    def _get_transaction(
        self,
        arguments: Payload,
    ) -> ToolResult:
        try:
            args = GetTransactionArguments.model_validate(arguments)
        except ValidationError as exc:
            return self._failure(
                code="INVALID_ARGUMENTS",
                message="Invalid transaction arguments.",
                details={"validation_error": str(exc)},
            )

        transactions = self._state["transactions"]

        transaction = transactions.get(args.transaction_id)

        if transaction is None:
            return self._failure(
                code="TRANSACTION_NOT_FOUND",
                message="Transaction does not exist.",
                details={
                    "transaction_id": args.transaction_id,
                },
            )

        return ToolResult(
            success=True,
            data={"transaction": transaction},
        )
