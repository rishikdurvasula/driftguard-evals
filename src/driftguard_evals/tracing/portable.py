"""Portable observations only. No execution or suite loading on read."""

import hashlib
import json
import os
import stat
from contextlib import contextmanager
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from pydantic import Field, StrictBool, ValidationError, model_validator

from driftguard_evals.references import Digest, Label, encode
from driftguard_evals.schemas import DriftGuardModel

MAX_BYTES = 8 * 1024 * 1024
MAX_EVENTS = 10000
MAX_FIELD = 65536
MAX_DEPTH = 32
Status = Literal["unavailable", "partial", "observed"]
Kind = Literal[
    "operation",
    "request",
    "dispatch",
    "success",
    "error",
    "returned",
    "rejected",
    "skipped",
    "unresolved",
    "ambiguous",
    "model_request",
    "model_response",
    "memory",
    "state",
    "operational",
]
START = {"operation", "request"}
END = {"success", "error", "returned", "rejected", "skipped", "unresolved", "ambiguous"}


class Coverage(DriftGuardModel):
    tools: Status = "unavailable"
    model: Status = "unavailable"
    memory: Status = "unavailable"
    state: Status = "unavailable"
    operational: Status = "unavailable"


class Event(DriftGuardModel):
    seq: int = Field(ge=1, strict=True)
    kind: Kind
    actor: Literal["assistant", "user", "environment", "system"] = "assistant"
    name: Label | None = None
    call_id: Digest | None = None
    token: Digest | None = None
    members: tuple[Digest, ...] | None = None
    changed: StrictBool | None = None

    @property
    def channel(self):
        if self.kind.startswith("model_"):
            return "model"
        if self.kind in ("memory", "state", "operational"):
            return self.kind
        return "tools"

    @model_validator(mode="after")
    def validate_event(self):
        if (self.kind == "memory") != (self.members is not None):
            raise ValueError("Invalid memory membership.")
        if self.changed is not None and self.kind not in END:
            raise ValueError("State change requires a terminal observation.")
        if self.call_id is not None and self.kind in ("memory", "state"):
            raise ValueError("Unexpected call reference.")
        if self.channel == "tools":
            if self.actor not in ("assistant", "user") or (
                self.kind in START and not self.name
            ):
                raise ValueError("Missing operation identity.")
            if self.kind != "operation" and self.call_id is None:
                raise ValueError("Missing call reference.")
        elif self.kind != "memory" and self.token is None:
            raise ValueError("Missing observation digest.")
        return self


class Trace(DriftGuardModel):
    schema_version: Literal[1] = 1
    trace_id: UUID = Field(default_factory=uuid4)
    suite: Label
    case: Label
    trial: Literal[0] = 0
    agent_revision: Label
    evaluator_revision: Label
    source: Literal["baseline", "test", "internal_v1"]
    task: Digest
    key_id: Digest
    provider: Label | None = None
    model_config_digest: Digest | None = None
    coverage: Coverage
    events: tuple[Event, ...] = Field(max_length=MAX_EVENTS)
    termination: Label
    passed: StrictBool | None
    invariants: dict[Label, StrictBool]
    required_invariants: tuple[Label, ...] = ()
    require_operations: StrictBool = False
    incomplete: tuple[Label, ...] = ()

    @model_validator(mode="after")
    def ordered(self):
        for i, event in enumerate(self.events, 1):
            if event.seq != i or getattr(self.coverage, event.channel) == "unavailable":
                raise ValueError("Event order or coverage inconsistent.")
        if self.passed is None and not self.incomplete:
            raise ValueError("Unscored trace requires incomplete status.")
        if len(self.required_invariants) != len(set(self.required_invariants)):
            raise ValueError("Duplicate invariant.")
        return self


def _scan(raw: bytes):
    """Bound token length, nesting and array cardinality before building Python objects."""
    if len(raw) > MAX_BYTES:
        raise ValueError("Trace exceeds 8 MiB.")
    stack = []
    start = None
    escape = False
    count = 0
    for i, b in enumerate(raw):
        if start is not None:
            if i - start - 1 > MAX_FIELD:
                raise ValueError("Trace field exceeds 64 KiB.")
            if escape:
                escape = False
            elif b == 92:
                escape = True
            elif b == 34:
                start = None
            continue
        if b == 34:
            start = i
        elif b in (91, 123):
            stack.append(0 if b == 91 else None)
            if len(stack) > MAX_DEPTH:
                raise ValueError("Trace nesting exceeds 32.")
        elif b in (93, 125) and stack:
            stack.pop()
        elif b == 44 and stack:
            count += 1
            if count > 300000:
                raise ValueError("Too many trace fields.")
            if stack[-1] is not None:
                stack[-1] += 1
                if stack[-1] >= MAX_EVENTS:
                    raise ValueError("Trace array exceeds 10000 items.")


def _unique(items):
    if len(dict(items)) != len(items):
        raise ValueError("Duplicate fields.")
    return dict(items)


def _bad_number(_):
    raise ValueError("Unsupported trace number.")


@contextmanager
def _parent(path: Path, create: bool):
    if ".." in path.parts or not path.name:
        raise ValueError("Unsafe trace path.")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(path.anchor or ".", flags)
    try:
        for part in path.parent.parts[int(path.is_absolute()) :]:
            if create:
                try:
                    os.mkdir(part, 0o700, dir_fd=fd)
                except FileExistsError:
                    pass
            new = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = new
        yield fd
    finally:
        os.close(fd)


def _publish(path: Path, raw: bytes):
    with _parent(path, True) as fd:
        tmp = uuid4().hex + ".tmp"
        handle = os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600, dir_fd=fd)
        try:
            with os.fdopen(handle, "wb") as f:
                f.write(raw)
                f.flush()
                os.fsync(f.fileno())
            os.link(tmp, path.name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
        finally:
            os.unlink(tmp, dir_fd=fd)


def serialize(trace: Trace) -> bytes:
    body = trace.model_dump(mode="json")
    raw = encode({"trace": body, "sha256": hashlib.sha256(encode(body)).hexdigest()})
    _scan(raw)
    return raw


def write_trace(trace: Trace, path: Path):
    _publish(Path(path), serialize(trace))


def load_trace(path: Path | str) -> Trace:
    path = Path(path)
    try:
        with _parent(path, False) as fd:
            if not stat.S_ISREG(
                os.stat(path.name, dir_fd=fd, follow_symlinks=False).st_mode
            ):
                raise ValueError("Expected regular trace file.")
            with os.fdopen(
                os.open(
                    path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd
                ),
                "rb",
            ) as f:
                if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                    raise ValueError("Expected regular trace file.")
                raw = f.read(MAX_BYTES + 1)
    except OSError:
        raise ValueError(
            "Cannot read trace. Check path and avoid symbolic links."
        ) from None
    _scan(raw)
    try:
        obj = json.loads(
            raw.decode("utf8"),
            object_pairs_hook=_unique,
            parse_float=_bad_number,
            parse_constant=_bad_number,
        )
        if set(obj) != {"trace", "sha256"}:
            raise ValueError
        body = obj["trace"]
        if type(body.get("schema_version")) is not int or body["schema_version"] != 1:
            raise LookupError
        if not {"trace_id", "trial"} <= body.keys() or type(body["trial"]) is not int:
            raise ValueError
        if hashlib.sha256(encode(body)).hexdigest() != obj["sha256"]:
            raise ArithmeticError
        return Trace.model_validate(body)
    except KeyError:
        raise ValueError("Missing trace fields.") from None
    except LookupError:
        raise ValueError("Unsupported trace version. Expected v1.") from None
    except ArithmeticError:
        raise ValueError("Trace digest mismatch. Obtain a trusted copy.") from None
    except (ValueError, TypeError, AttributeError, ValidationError):
        raise ValueError("Malformed trace. Check schema and integrity.") from None
