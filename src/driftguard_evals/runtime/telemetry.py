"""Parse explicit provider flags independently of request correlation."""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Literal

from driftguard_evals.schemas import DriftGuardModel

Status = Literal["positive", "negative", "unavailable", "ambiguous"]
_FLAG = re.compile(
    r"\b(truncated|context_shift)\s*[=:]\s*(0|1|true|false)(?=$|[\s,;])", re.IGNORECASE
)


@dataclass(frozen=True)
class LogEvent:
    field: Literal["truncated", "context_shift"]
    value: bool
    request_id: str | None


def parse_log(line: str, *, request_id: str | None = None) -> tuple[LogEvent, ...]:
    """Supply an ID only when independently correlated, never from timing alone."""
    events = [
        LogEvent(key.lower(), value.lower() in ("1", "true"), request_id)
        for key, value in _FLAG.findall(line)
    ]
    if re.search(
        r"(?:^|[:|]\s*)context shift(?:\s+-|,|$)", line.strip(), re.IGNORECASE
    ):
        events.append(LogEvent("context_shift", True, request_id))
    return tuple(events)


class Observation(DriftGuardModel):
    status: Status
    source: Literal["provider", "log", "none"]
    log_status: Status


class RequestTelemetry(DriftGuardModel):
    truncation: Observation
    context_shift: Observation


def request_telemetry(
    request_id: str,
    events: Iterable[LogEvent],
    *,
    provider: Mapping[str, object] | None = None,
) -> RequestTelemetry:
    if not request_id.strip():
        raise ValueError("Request identity is required.")
    window = tuple(e for e in events if e.request_id in (None, request_id))

    def observe(field):
        related = [e for e in window if e.field == field]
        values = {e.value for e in related}
        log = "unavailable"
        if len(values) > 1 or any(e.request_id is None for e in related):
            log = "ambiguous"
        elif values:
            log = "positive" if True in values else "negative"
        value = (provider or {}).get(field)
        if isinstance(value, bool):
            return Observation(
                status="positive" if value else "negative",
                source="provider",
                log_status=log,
            )
        return Observation(
            status=log, source="none" if not related else "log", log_status=log
        )

    return RequestTelemetry(
        truncation=observe("truncated"), context_shift=observe("context_shift")
    )
