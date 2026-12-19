"""Frozen model transport, request accounting, and block reservations."""

import base64
import json
import platform
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from urllib.request import urlopen

from driftguard_evals.memory.ollama import OllamaEmbedder
from driftguard_evals.runtime.agent import RunLimits
from driftguard_evals.runtime.model import AgentModel, ModelError
from driftguard_evals.runtime.ollama import OllamaModel, OllamaSettings

MODEL = "359d7dd4bcdab3d86b87d73ac27966f4dbb9f5efdfcc75d34a8764a09474fae7"
EMBEDDER = "85462619ee721b466c5927d109d4cb765861907d5417b9109caebc4e614679f1"
LIMITS = RunLimits(max_turns=6, max_tool_calls=8)


def settings(seed: int) -> OllamaSettings:
    return OllamaSettings(seed=seed, num_predict=4096, timeout_seconds=360)


def verify_provider() -> dict:
    def get(endpoint):
        with urlopen(f"http://127.0.0.1:11434/api/{endpoint}", timeout=15) as response:
            return json.load(response)

    version = get("version")
    models = {row["name"]: row["digest"] for row in get("tags")["models"]}
    if (
        version.get("version") != "0.40.22"
        or models.get("qwen3:4b") != MODEL
        or models.get("embeddinggemma:latest") != EMBEDDER
    ):
        raise ValueError(
            "Installed Ollama version or model digests violate protocol v1."
        )
    return {
        "version": version,
        "models": models,
        "hardware": platform.uname()._asdict(),
    }


class Budget:
    def __init__(
        self,
        root: Path,
        *,
        max_attempts: int = 900,
        hours: float = 24,
        server_log: Path | None = None,
    ):
        if not 1 <= max_attempts <= 900 or not 0 < hours <= 24:
            raise ValueError("Invalid evaluation budget.")
        self.root = root
        self.started = perf_counter()
        self.deadline = self.started + hours * 3600
        self.maximum = max_attempts
        self.attempts = 0
        self.events: list[dict] = []
        self.interrupted = False
        self.blocked = False
        self.server_log = server_log
        self.log_start = server_log.stat().st_size if server_log else 0
        self.log_offset = self.log_start

    def archive_server_log(self):
        if self.server_log is not None:
            with self.server_log.open("rb") as source:
                source.seek(self.log_start)
                with (self.root / "ollama.log").open("xb") as target:
                    target.write(source.read())

    def server_events(self):
        if self.server_log is None:
            return {}
        with self.server_log.open("rb") as stream:
            if self.server_log.stat().st_size < self.log_offset:
                raise ValueError("Ollama evaluation log was truncated or rotated.")
            stream.seek(self.log_offset)
            lines = stream.read().lower()
            self.log_offset = stream.tell()
        return {
            "server_context_shift": b"context shift" in lines,
            "server_truncation": b"truncat" in lines,
        }

    def reserve(self, executions: int) -> bool:
        available = (
            not self.blocked
            and perf_counter() < self.deadline
            and self.attempts + executions * LIMITS.max_turns <= self.maximum
        )
        if not available:
            self.blocked = True
        return available

    def append(self, event: dict) -> None:
        event["utc"] = datetime.now(UTC).isoformat()
        self.events.append(event)
        with (self.root / "requests.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(event) + "\n")

    def model(
        self, label: str, seed: int, supplied: AgentModel | None = None
    ) -> AgentModel:
        budget = self
        raw: list[bytes] = []
        upstream = supplied or OllamaModel(
            settings(seed), observe_response=lambda data, _: raw.append(data)
        )
        recorded = upstream.settings()
        if supplied is None and recorded != OllamaModel(settings(seed)).settings():
            raise ValueError("Frozen model settings mismatch.")

        class Metered:
            def settings(self):
                return recorded.copy()

            def complete(self, messages, tools):
                if (
                    perf_counter() >= budget.deadline
                    or budget.attempts >= budget.maximum
                ):
                    budget.interrupted = True
                    raise ModelError(
                        "model_request_error",
                        "Protocol request launch budget exhausted.",
                    )
                budget.attempts += 1
                request_id = budget.attempts
                budget.append({"kind": "chat-start", "id": request_id, "arm": label})
                raw.clear()
                started = perf_counter()
                event = {"kind": "chat-end", "id": request_id, "arm": label}
                try:
                    reply = upstream.complete(messages, tools)
                    if supplied is not None:
                        event["scripted_reply"] = reply.model_dump(mode="json")
                    return reply
                except ModelError as error:
                    event["error"] = str(error)
                    raise
                finally:
                    if raw:
                        try:
                            event["reply"] = json.loads(raw[0])
                        except (ValueError, UnicodeError):
                            event["raw_base64"] = base64.b64encode(raw[0]).decode(
                                "ascii"
                            )
                    event["seconds"] = perf_counter() - started
                    try:
                        event.update(budget.server_events())
                    finally:
                        budget.append(event)

        return Metered()

    def embedder(self, label, upstream=None):
        budget = self
        model = upstream or OllamaEmbedder()

        class Metered:
            def settings(self):
                return model.settings()

            def embed(self, text):
                started = perf_counter()
                event = {"kind": "embedding", "arm": label}
                try:
                    return model.embed(text)
                except ValueError as error:
                    event["error"] = str(error)
                    raise
                finally:
                    event["seconds"] = perf_counter() - started
                    budget.append(event)

        return Metered()
