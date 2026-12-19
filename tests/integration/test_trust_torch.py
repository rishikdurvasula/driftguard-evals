"""Optional end-to-end verification for the PyTorch backend."""

import json
from importlib.util import find_spec
from uuid import UUID

import pytest

from driftguard_evals.trust.records import TrustDataset, TrustExample, TrustFeatures
from driftguard_evals.trust.training import (
    TrainingConfig,
    load_predictor,
    train_trust_policy,
)

pytestmark = [
    pytest.mark.ml,
    pytest.mark.skipif(
        find_spec("torch") is None, reason="Optional PyTorch dependency is unavailable."
    ),
]


def example(index, *, negative=False, utility=True, action=True):
    return TrustExample(
        group=f"g{index}",
        task_family=f"task-{index}",
        episode_id=UUID(int=index + 1),
        features=TrustFeatures(
            similarity=-1 if negative else 1,
            recency=0.5,
            context_position=0,
            curated=True,
            contract="unknown",
        ),
        action=("suppress" if negative else "reuse") if action else None,
        utility=(-1 if negative else 1) if utility else None,
        weight=0.8,
        observed_success=0.5,
        evidence=(),
    )


@pytest.mark.parametrize("device", ["cpu", "mps"])
def test_train_reload_and_infer_with_masked_targets(tmp_path, device):
    if device == "mps":
        import torch

        if not torch.backends.mps.is_available():
            pytest.skip("PyTorch MPS backend is unavailable.")
    dataset = TrustDataset(
        split_seed=42,
        embedding_settings=None,
        train=(
            example(0),
            example(1, negative=True),
            example(2, utility=False),
            example(3, negative=True, action=False),
            example(4),
        ),
        validation=(example(5, negative=True), example(6)),
        test=(example(7), example(8, negative=True)),
        audit=(),
    )
    path = tmp_path / "trained"
    metrics = train_trust_policy(
        dataset,
        path,
        TrainingConfig(
            epochs=8,
            patience=2,
            batch_size=2,
            hidden_size=6,
            device=device,
        ),
    )
    assert 1 <= metrics["best_epoch"] <= 8
    assert metrics["test"]["action_rows"] == 2
    assert metrics["test"]["utility_rows"] == 2
    assert set(metrics["class_counts"]) == {"reuse", "suppress"}
    assert json.loads((path / "metrics.json").read_text()) == metrics
    assert (
        TrustDataset.model_validate_json((path / "dataset.json").read_bytes())
        == dataset
    )
    predictor = load_predictor(path / "checkpoint.pt", device=device)
    assert predictor is not None
    prediction = predictor.predict(dataset.test[0].features)
    assert prediction is not None and prediction.utility is not None
    assert prediction.probabilities[1] == 0
    assert sum(prediction.probabilities) == pytest.approx(1)
