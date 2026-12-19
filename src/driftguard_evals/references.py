"""Private immutable local references. Only publication takes a writer lock."""

import hashlib
import hmac
import json
import os
import secrets
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Annotated, Literal

from pydantic import Field, StrictBool, StringConstraints, ValidationError

from driftguard_evals.schemas import DriftGuardModel

Label = Annotated[
    str, StringConstraints(strict=True, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}$")
]
Digest = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class Event(DriftGuardModel):
    actor: Literal["assistant", "user"]
    name: Label
    arguments: Digest
    result: Digest
    incomplete: StrictBool = False


class Grade(DriftGuardModel):
    passed: StrictBool
    invariants: dict[Label, StrictBool]
    events: tuple[Event, ...] | None


class Snapshot(DriftGuardModel):
    schema_version: Literal[1] = 1
    suite: Label
    revision: Label
    evaluator_revision: Label
    fingerprints: dict[Label, Digest]
    required_invariants: tuple[Label, ...]
    require_operations: StrictBool
    grades: dict[Label, Grade] = Field(min_length=1)
    previous: Digest | None


def encode(data) -> bytes:
    return json.dumps(
        data, sort_keys=True, allow_nan=False, separators=(",", ":")
    ).encode()


def fingerprint(key: bytes, data) -> str:
    return hmac.digest(key, encode(data), "sha256").hex()


def _atomic(path: Path, data: bytes, *, replace=False):
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            stream.close()
            if replace:
                os.replace(temp, path)
            else:
                os.link(temp, path)
        finally:
            temp.unlink(missing_ok=True)


class Store:
    def __init__(self, root: Path, suite: str):
        self.folder = Path(root) / "baselines" / suite
        self.pointer = self.folder / "current.json"
        self.secret = self.folder / "comparison.key"

    def read(self) -> tuple[str, Snapshot, bytes]:
        try:
            digest = json.loads(self.pointer.read_bytes())["digest"]
            if (
                not isinstance(digest, str)
                or len(digest) != 64
                or any(c not in "0123456789abcdef" for c in digest)
            ):
                raise ValueError
            key = self.secret.read_bytes()
            raw = (self.folder / (digest + ".json")).read_bytes()
            if len(key) != 32 or hashlib.sha256(raw).hexdigest() != digest:
                raise ValueError
            envelope = json.loads(raw)
            snap = Snapshot.model_validate(envelope["snapshot"])
            if not hmac.compare_digest(
                envelope["mac"], fingerprint(key, envelope["snapshot"])
            ):
                raise ValueError
            return digest, snap, key
        except (FileNotFoundError, KeyError, ValueError, TypeError, ValidationError):
            raise ValueError(
                "Missing or corrupt baseline. Check the approved snapshot, key and current.json."
            ) from None

    @contextmanager
    def writer(self, expected):
        self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        lock = self.folder / ".writer"
        try:
            lock.mkdir()
        except FileExistsError:
            raise ValueError(
                "Baseline writer busy. Check for an active writer before clearing a stale lock."
            ) from None
        try:
            current = self.read()[0] if self.pointer.exists() else None
            if current != expected:
                raise ValueError(
                    "Baseline changed or already exists. Supply its current digest with --replace."
                )
            if not self.secret.exists():
                _atomic(self.secret, secrets.token_bytes(32))
            key = self.secret.read_bytes()
            if len(key) != 32:
                raise ValueError("Invalid comparison key.")
            yield key
        finally:
            lock.rmdir()

    def publish(self, snapshot: Snapshot, key: bytes) -> str:
        body = snapshot.model_dump(mode="json")
        raw = encode({"snapshot": body, "mac": fingerprint(key, body)})
        digest = hashlib.sha256(raw).hexdigest()
        target = self.folder / (digest + ".json")
        if not target.exists():
            _atomic(target, raw)
        if target.read_bytes() != raw:
            raise ValueError("Snapshot content mismatch.")
        _atomic(self.pointer, encode({"digest": digest}), replace=True)
        return digest
