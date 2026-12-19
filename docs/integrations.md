# Custom integrations

Start with the [external counter example](../examples/external_integration.py). It registers a custom environment adapter and tool, executes with scripted responses, and restores the captured final snapshot.

An `EnvironmentAdapter` supplies a stable name and revision, a factory from JSON state and behavior profile, and an independent evaluator factory. Implement `BaseEnvironment.list_tools()` and dispatch tool handlers keyed by tool name. Use `register_tool` to build the mapping. Register the adapter with `register_environment` and pass the resulting registry to the workflow, or pass its environment mapping to `run_scenario`.

To connect a custom agent, adapt its turn boundary to `AgentModel`. Its `complete(messages, tools)` method receives the current conversation and declared tools and returns an `AssistantMessage`. DriftGuard owns sequencing, bounded execution, and feedback. Use `settings()` to expose reproducibility metadata and `register_model` to provide a factory that constructs a fresh instance each run. Pass an explicit revision when behavior changes.

## Replay contract

- The factory must reconstruct an environment that can restore the entire pre-execution state. Include counters, pending operations, and other state that influences tools.
- Bump behavior or schema versions when applicable and keep tool definitions consistent with the restored behavior profile.
- Bind tool effects to an isolated sandbox or simulator. Record or control external inputs, clocks, randomness, and mutable services. A trace cannot undo production side effects.
- Evaluate independently from final state. Keep benchmark reference calls, grading targets, and stale-memory labels outside prompts and policy features.
- Treat execution artifacts as private by default. Inspect messages, memory content, calls, results, state, settings, and local paths before sharing.

For a workflow that applies repair and learned trust together, activate the accepted repair in an `OverlayJournal`, apply it to the retrieved context for the active behavior version, and supply that context through `fixed_memory`. The trust policy runs on the resulting context.
