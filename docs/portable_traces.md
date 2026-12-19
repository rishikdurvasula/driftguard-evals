# Portable traces v1

Milestone 4 implements the developer-approved 1A, 2A and 3A choices. See [usage](getting_started.md#record-compare-and-inspect). Recording is optional. No additional runtime dependencies are required.

## Contract and boundaries

- Each file contains one trace and the SHA-256 of its canonical JSON body. Trace carries UUID, schema version, suite, case, single trial index 0, revisions, keyed task identity, comparison key identifier, source, event array, channel coverage, termination, verdict, invariants, requirements and incompleteness reasons. Source identifies the execution path. A recorded reference attempt does not certify approval.
- Events have contiguous sequence numbers, actor, kind and optional public name, keyed call reference, content digest, ordered memory tokens or explicit state-change evidence. Model requests and replies, memory lists, state checkpoints and operational observations are optional. Supplied order is preserved. Returned operation summaries arrive after explicit observations and cannot establish timing inside the agent.
- Use observe during a synchronous call. It is inactive outside recording. Record unique IDs within each participant. A request may be dispatched, explicitly rejected, skipped, unresolved or ambiguous. A success, error or generic return records the available response. Success alone supplies no evidence of state mutation. Historical projection derives local call IDs from turn and slot. Budget rejection and skipped suffixes rely on the internal v1 runtime contract.
- Observed tools with zero calls differ from tools unavailable. Partial capture and required gaps are visible. A recording limit stops collecting additional events without retrying the agent. When feasible, a partial trace is written and requested capture failure results in exit 3. Recording failure blocks a new approval. Already published trace files remain if later cases fail. Use a fresh output directory on retry.
- diff_traces compares matching identities and evaluator requirements, aligns operations per actor, and reports transitions and the earliest comparable event difference. IDs and random trace UUIDs are excluded from equality. Public playback and diff accept portable JSON only. Use project_trace on a validated internal ExecutionTrace with a 32-byte key and explicit identity labels, then write_trace. Existing archives and SQLite schemas stay unchanged.
- Exit 0 means inspection succeeded or no new loss was established on a complete comparison. Exit 1 means matched task loss or invariant regression. Exit 2 indicates invalid, corrupt, incompatible or unsupported input. Exit 3 means operational failure or incomplete comparison. Mixed failures retain observed losses. Optional unavailable channels are listed. Partial evidence can prevent a complete comparison. Replay has only the playback mode.

## Privacy and safety

Comparison tokens use domain-separated HMAC-SHA256 derived from the local suite secret. SDK users can pass the same independent 32-byte trace_key to both recordings in trusted CI. Do not copy the baseline key into traces. If key IDs differ, payload changes cannot be inferred and matched correctness is withheld. Public labels, repeated patterns, counts and outcomes can still disclose information.

Raw content is excluded by default. Only explicit string observations marked private=True with simultaneous private_content=True or --private-content can produce a separate UUID-named sidecar under the private storage root's private-traces directory. Pass only pre-sanitized text. A credential-pattern filter provides limited additional protection. Private files are never consulted during playback or comparison. Keep both directories out of source control. Suite execution itself is trusted Python.

The reader bounds file reads to 8 MiB plus one sentinel byte. A lexical pass checks string size (64 KiB encoded), nesting (32 levels), array counts (10,000) and total separators before JSON decoding. Duplicate keys, invalid numeric forms, malformed schemas, unknown versions and digest mismatches are rejected. A checksum alone provides no producer authentication. Verify an independent trusted digest before relying on external evidence. Files are created privately through exclusive publication. Paths reject parent traversal and symbolic links. Directory-relative handling and hard links target local POSIX filesystems. Large edited operation sequences over four million alignment pairs return incomplete instead of invoking quadratic matching.

## Verification and release backlog

AI-assisted offline checks covered the installed cart demo from both wheel and source archive. The check replaces suite.py with an import-time failure before playback and diff, then checks recorded files for mutation. Failing spies cover suite loading, model calls, tool dispatch, snapshot restore, sockets, DNS and subprocess creation. These checks cover the exercised paths and provide no process sandbox.

Twenty archived scripted trials generated from research-v1 validated through the existing archive reader. Each projected outcome matched, A/A comparison showed no divergence, and the archived bytes were unchanged. No locked or live evaluation ran.

Keep build caches outside excluded checkout paths. Human onboarding time, remote CI, package registration eligibility, external executable ownership, trusted digest and secret provisioning in consumer CI, and stale writer recovery remain release follow-ups.
