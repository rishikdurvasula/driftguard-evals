from pathlib import Path

from driftguard_evals.benchmarks import load_payment_benchmark
from driftguard_evals.memory.records import MemoryEpisode, MemoryProvenance
from driftguard_evals.memory.retrieval import MemoryRetriever, RetrievalSettings
from driftguard_evals.memory.store import MemoryStore
from driftguard_evals.runtime.agent import ExecutionTrace
from driftguard_evals.runtime.model import AssistantMessage, ScriptedModel
from driftguard_evals.runtime.payment_benchmark import run_payment_benchmark
from driftguard_evals.trust.evaluation import compare_policies
from driftguard_evals.trust.policy import TrustPolicy, TrustSettings
from driftguard_evals.trust.records import TrustPrediction

SCENARIO = load_payment_benchmark(
    Path(__file__).resolve().parents[2] / "benchmarks" / "semantic.json"
)
WRONG = "create_payment amount uses cents."
RIGHT = "create_payment amount must be specified in whole dollars."


class Predictor:
    identity = "fixture"

    def __init__(self, prediction):
        self.prediction = prediction

    def predict(self, features):
        return self.prediction


class Embedder:
    def settings(self):
        return {"provider": "fixture", "version": 1}

    def embed(self, text):
        return (1.0, 0.5)


def corpus(tmp_path):
    store = MemoryStore(tmp_path / "seed.sqlite")
    episodes = [
        MemoryEpisode(
            content=text,
            provenance=MemoryProvenance(kind="curated", source="fixture"),
        )
        for text in ("Unrelated historical note.", RIGHT, WRONG)
    ]
    for episode in episodes:
        store.add(episode)
    return store, episodes


def test_rules_override_model_and_uncertainty_falls_back_without_backfill(tmp_path):
    store, episodes = corpus(tmp_path)
    retriever = MemoryRetriever(store, RetrievalSettings(policy="recency", limit=2))
    model = ScriptedModel((AssistantMessage(content="No payment."),))
    policy = TrustPolicy(
        Predictor(TrustPrediction(utility=-0.9, probabilities=(0.4, 0.2, 0.4))),
        embedder=Embedder(),
    )
    trace = run_payment_benchmark(
        SCENARIO, model, drifted=True, memory=retriever, trust_policy=policy
    )
    conflict, uncertain = trace.trust.decisions
    assert conflict.action == "revalidate" and not conflict.included
    assert conflict.prediction is None and conflict.reason == "contract_contradiction"
    assert uncertain.reason == "low_confidence" and uncertain.included
    assert trace.memory_context.episodes == (episodes[1],)
    assert (
        WRONG not in trace.messages[0].content
        and episodes[0].content not in trace.messages[0].content
    )
    assert trace.trust.settings["predictor"] == "fixture"
    assert ExecutionTrace.model_validate_json(trace.model_dump_json()) == trace


def test_hybrid_suppresses_only_supported_harm_and_keeps_confirmed_revalidation(
    tmp_path,
):
    store, episodes = corpus(tmp_path)
    memory = MemoryRetriever(store, RetrievalSettings(policy="recency"))

    def assess(predictor, embedder=None, settings=None):
        return run_payment_benchmark(
            SCENARIO,
            ScriptedModel((AssistantMessage(content="Stopped."),)),
            drifted=True,
            memory=memory,
            trust_policy=TrustPolicy(predictor, embedder=embedder, settings=settings),
        )

    harm = Predictor(TrustPrediction(utility=-0.7, probabilities=(0.01, 0.01, 0.98)))
    assert assess(harm).trust.decisions[2].reason == "missing_features"
    assert assess(None).trust.decisions[2].reason == "predictor_unavailable"
    predictions = assess(harm, Embedder()).trust.decisions
    assert predictions[2].action == "suppress" and not predictions[2].included

    mismatch = Predictor(harm.prediction)
    mismatch.embedding_settings = {"provider": "different"}
    assert (
        assess(mismatch, Embedder()).trust.decisions[1].reason
        == "embedding_settings_mismatch"
    )

    check = Predictor(TrustPrediction(probabilities=(0.01, 0.98, 0.01)))
    checked = assess(check, Embedder(), TrustSettings(require_similarity=False))
    assert checked.trust.decisions[1].action == "revalidate"
    assert checked.memory_context.episodes == (episodes[1],)


def test_matched_downstream_comparisons_with_a_scripted_regression(tmp_path):
    store, _ = corpus(tmp_path)

    class ContextModel(ScriptedModel):
        def complete(self, messages, tools):
            if len(messages) > 2:
                return AssistantMessage(content="Done.")
            call = (
                SCENARIO.baseline.steps[0].call
                if WRONG in messages[0].content
                else SCENARIO.corrected.steps[0].call
            )
            return AssistantMessage(tool_calls=(call,))

    metrics = compare_policies(
        [SCENARIO],
        store,
        lambda task_id, seed: ContextModel(()),
        embedder_factory=Embedder,
        repetitions=2,
    )
    assert set(metrics) == {
        "memoryless",
        "recency",
        "similarity",
        "contract_rules",
        "version_aware",
    }
    assert metrics["recency"].task_success_rate == 0
    assert metrics["contract_rules"].regression_recovery_rate == 1
    assert metrics["contract_rules"].revalidation_requests == 2
    assert metrics["contract_rules"].newly_failed_tasks == 0
