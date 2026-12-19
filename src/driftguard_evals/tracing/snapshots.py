import hashlib
import json
from uuid import uuid4

from driftguard_evals.environments.base import BaseEnvironment
from driftguard_evals.schemas import EnvironmentSnapshot, Payload

# -----------------------------------------
# Snapshot-specific exceptions
# -----------------------------------------


class SnapshotError(Exception):
    """Base exception for snapshot failures."""


class SnapshotIntegrityError(SnapshotError):
    """Snapshot state does not match its fingerprint."""


class SnapshotCompatibilityError(SnapshotError):
    """Snapshot is incompatible with the target environment."""


# -----------------------------------------
# Canonical serialization and hashing
# -----------------------------------------


def canonical_json(state: Payload) -> str:
    """Serialize state using consistent JSON formatting."""

    return json.dumps(
        state,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def state_fingerprint(state: Payload) -> str:
    """Generate a deterministic SHA-256 state fingerprint."""

    serialized = canonical_json(state)

    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


# -----------------------------------------
# Snapshot management
# -----------------------------------------


class SnapshotManager:
    """Capture and restore caller-owned environment snapshots."""

    def capture(
        self,
        environment: BaseEnvironment,
    ) -> EnvironmentSnapshot:
        """Capture state and attach snapshot metadata."""

        state = environment.snapshot()

        return EnvironmentSnapshot(
            snapshot_id=uuid4(),
            environment_type=environment.environment_type,
            schema_version=environment.schema_version,
            behavior_version=environment.behavior_version,
            state=state,
            fingerprint=state_fingerprint(state),
        )

    def verify(
        self,
        snapshot: EnvironmentSnapshot,
    ) -> bool:
        """Check whether snapshot state matches its fingerprint."""

        try:
            actual_fingerprint = state_fingerprint(snapshot.state)
        except (TypeError, ValueError, UnicodeError):
            return False

        return actual_fingerprint == snapshot.fingerprint

    def _validate_compatibility(
        self,
        environment: BaseEnvironment,
        snapshot: EnvironmentSnapshot,
    ) -> None:
        """Reject incompatible environment types, schemas, or behaviors."""

        if environment.environment_type != snapshot.environment_type:
            raise SnapshotCompatibilityError(
                "Environment type mismatch: "
                f"expected {environment.environment_type}, "
                f"received {snapshot.environment_type}."
            )

        if environment.schema_version != snapshot.schema_version:
            raise SnapshotCompatibilityError(
                "Schema version mismatch: "
                f"expected {environment.schema_version}, "
                f"received {snapshot.schema_version}."
            )

        if environment.behavior_version != snapshot.behavior_version:
            raise SnapshotCompatibilityError(
                "Behavior version mismatch: "
                f"expected {environment.behavior_version}, "
                f"received {snapshot.behavior_version}."
            )

    def restore(
        self,
        environment: BaseEnvironment,
        snapshot: EnvironmentSnapshot,
    ) -> None:
        """Restore a compatible, verified snapshot."""

        # Isolate the supplied snapshot before checking it.
        candidate = snapshot.model_copy(deep=True)

        # Reject incompatible snapshots before mutation.
        self._validate_compatibility(
            environment,
            candidate,
        )

        # Reject modified or corrupted snapshot contents.
        if not self.verify(candidate):
            raise SnapshotIntegrityError(
                "Snapshot fingerprint does not match its state."
            )

        # Reuse the existing environment restoration logic.
        environment.restore(candidate.state)
