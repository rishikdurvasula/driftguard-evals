"""Replay an archived payment execution under an explicit memory context."""

from collections.abc import Callable
from copy import deepcopy
from time import perf_counter
from uuid import uuid4

from driftguard_evals.adapters import EnvironmentAdapter, resolve_adapter
from driftguard_evals.diagnosis.evidence import (
    Intervention,
    ReplayExecution,
    ReplayMetrics,
    ReplayReference,
)
from driftguard_evals.memory.records import MemoryContext
from driftguard_evals.memory.retrieval import render_memory_context
from driftguard_evals.runtime.agent import ExecutionTrace, run_agent
from driftguard_evals.runtime.model import AgentModel, PromptMessage, ScriptedModel
from driftguard_evals.schemas import Payload
from driftguard_evals.tracing.snapshots import SnapshotManager, state_fingerprint

ReplayModelFactory = Callable[[Payload, int], AgentModel]
ReplayCache = dict[str, ReplayExecution]


def apply_intervention(
    context: MemoryContext, intervention: Intervention
) -> MemoryContext:
    selected = set(intervention.episode_ids)
    original_ids = {episode.memory_id for episode in context.episodes}
    if not selected <= original_ids:
        raise ValueError(
            "Interventions must target episodes from the supplied context."
        )
    replacement = intervention.replacement
    if replacement is not None and replacement.memory_id in original_ids - selected:
        raise ValueError("Replacement ID collides with an unaffected episode.")
    episodes = []
    for episode in context.episodes:
        if episode.memory_id not in selected:
            episodes.append(episode)
        elif replacement is not None:
            episodes.append(replacement)
    remaining = tuple(episodes)
    return MemoryContext(
        policy=context.policy,
        episodes=remaining,
        rendered_context=render_memory_context(remaining),
        embedding_settings=context.embedding_settings,
    )


class EnvironmentReplay:
    def __init__(
        self,
        trace: ExecutionTrace,
        seed_corpus_fingerprint: str,
        model_factory: ReplayModelFactory,
        deterministic_model_key: str | None,
        cache: ReplayCache,
        adapter: EnvironmentAdapter | None = None,
    ) -> None:
        self.original = trace
        self.seed_corpus_fingerprint = seed_corpus_fingerprint
        self.model_factory = model_factory
        self.deterministic_model_key = deterministic_model_key
        self.cache = cache
        self.profile = trace.behavior_profile or {}
        self.adapter = adapter or resolve_adapter(
            trace.initial_snapshot.environment_type
        )
        self.system_prompt = self._recover_system_prompt()
        self.snapshots = SnapshotManager()

    def _recover_system_prompt(self) -> str:
        system, user = self.original.messages[:2]
        if (
            not isinstance(system, PromptMessage)
            or system.role != "system"
            or not isinstance(user, PromptMessage)
            or user.role != "user"
            or user.content != self.original.task.instruction
        ):
            raise ValueError("Original prompts are incompatible with replay.")
        memory = self.original.memory_context
        if memory is None or not memory.rendered_context:
            return system.content
        suffix = "\n\n" + memory.rendered_context
        if not system.content.endswith(suffix):
            raise ValueError(
                "Original system prompt does not match the traced memory context."
            )
        return system.content.removesuffix(suffix)

    def execute(
        self, context: MemoryContext | None, seed: int
    ) -> tuple[ReplayReference, ReplayExecution, bool]:
        original = self.original
        settings = deepcopy(original.model_settings)
        if "seed" in settings:
            settings["seed"] = seed
        environment = self.adapter.environment(
            original.initial_snapshot.state, self.profile
        )
        self.snapshots.restore(environment, original.initial_snapshot)
        if tuple(environment.list_tools()) != original.tools:
            raise ValueError("Replay tool definitions differ from the archive.")
        fingerprint = state_fingerprint(
            {
                "replay_version": 1,
                "evaluator": f"{self.adapter.name}@{self.adapter.revision}",
                "seed_corpus": self.seed_corpus_fingerprint,
                "environment_type": original.initial_snapshot.environment_type,
                "schema_version": original.initial_snapshot.schema_version,
                "behavior_version": original.initial_snapshot.behavior_version,
                "initial_state": original.initial_snapshot.state,
                "profile": self.profile,
                "system_prompt": self.system_prompt,
                "task": original.task.model_dump(mode="json"),
                "tools": [tool.model_dump(mode="json") for tool in original.tools],
                "limits": original.limits.model_dump(mode="json"),
                "context": context.model_dump(mode="json")
                if context is not None
                else None,
                "model": settings,
                "model_identity": self.deterministic_model_key,
                "seed": seed,
            }
        )
        cached = (
            self.cache.get(fingerprint)
            if self.deterministic_model_key is not None
            else None
        )
        if cached is not None:
            if cached.configuration_fingerprint != fingerprint:
                raise ValueError("Cached replay fingerprint does not match its key.")
            return (
                ReplayReference(
                    replay_id=cached.replay_id,
                    configuration_fingerprint=fingerprint,
                    cache_hit=True,
                ),
                cached.model_copy(deep=True),
                True,
            )

        model = self.model_factory(deepcopy(settings), seed)
        if model.settings() != settings:
            raise ValueError(
                "Replay model settings differ from the matched configuration."
            )
        started = perf_counter()
        trace = run_agent(
            original.task,
            environment,
            self.adapter.evaluator(),
            model,
            limits=original.limits,
            behavior_profile=original.behavior_profile,
            fixed_memory=context,
            system_prompt=self.system_prompt,
        )
        elapsed = perf_counter() - started
        if trace.model_settings != settings:
            raise ValueError("Replay model settings changed before execution.")
        record = ReplayExecution(
            replay_id=uuid4(),
            configuration_fingerprint=fingerprint,
            trace=trace,
            metrics=ReplayMetrics.from_trace(trace, elapsed),
        )
        # Provider failures can be transient even for a deterministic model.
        if self.deterministic_model_key is not None and trace.termination_reason in {
            "completed",
            "turn_limit",
            "tool_call_limit",
        }:
            self.cache[fingerprint] = record.model_copy(deep=True)
        scripted = (
            isinstance(model, ScriptedModel) or settings.get("provider") == "scripted"
        )
        return (
            ReplayReference(
                replay_id=record.replay_id,
                configuration_fingerprint=fingerprint,
                cache_hit=False,
            ),
            record,
            scripted,
        )


# Compatibility with earlier SDK consumers.
PaymentReplay = EnvironmentReplay
