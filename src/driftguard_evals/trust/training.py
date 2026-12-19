"""Dependency-light preprocessing and optional PyTorch training and inference."""

from collections import Counter
from hashlib import sha256
from importlib import import_module
from math import sqrt
from pathlib import Path
from statistics import fmean, pstdev
from tempfile import TemporaryDirectory
from typing import Annotated, Literal

from pydantic import Field

from driftguard_evals.schemas import DriftGuardModel, Payload, SchemaVersion
from driftguard_evals.tracing.snapshots import state_fingerprint
from driftguard_evals.trust.records import (
    ACTIONS,
    TrustDataset,
    TrustExample,
    TrustFeatures,
    TrustPrediction,
)

Positive = Annotated[float, Field(gt=0, allow_inf_nan=False)]


class Preprocessing(DriftGuardModel):
    mean: tuple[float, ...]
    scale: tuple[Positive, ...]

    @classmethod
    def fit(cls, train: tuple[TrustExample, ...]) -> "Preprocessing":
        if not train:
            raise ValueError("Training examples are required to fit preprocessing.")
        columns = tuple(zip(*(row.features.vector() for row in train), strict=True))
        return cls(
            mean=tuple(fmean(column) for column in columns),
            scale=tuple(pstdev(column) or 1.0 for column in columns),
        )

    def transform(self, features: TrustFeatures) -> tuple[float, ...]:
        return tuple(
            (value - mean) / scale
            for value, mean, scale in zip(
                features.vector(),
                self.mean,
                self.scale,
                strict=True,
            )
        )


class TrainingConfig(DriftGuardModel):
    seed: Annotated[int, Field(strict=True, ge=0)] = 42
    hidden_size: SchemaVersion = 24
    epochs: SchemaVersion = 100
    patience: SchemaVersion = 10
    batch_size: SchemaVersion = 32
    min_train_examples: SchemaVersion = 4
    learning_rate: Positive = 0.003
    utility_loss_weight: Positive = 1.0
    action_loss_weight: Positive = 1.0
    device: Literal["cpu", "mps", "auto"] = "cpu"


class CheckpointMetadata(DriftGuardModel):
    checkpoint_version: Literal[1] = 1
    feature_version: Literal[1] = 1
    preprocessor: Preprocessing
    config: TrainingConfig
    embedding_settings: Payload | None
    dataset_fingerprint: str
    trained_classes: tuple[int, ...]
    utility_trained: bool


class PredictiveMetrics(DriftGuardModel):
    action_rows: int
    utility_rows: int
    accuracy: float | None = None
    macro_f1: float | None = None
    brier_score: float | None = None
    expected_calibration_error: float | None = None
    utility_rmse: float | None = None
    incorrect_suppressions: int = 0


def predictive_metrics(
    rows: tuple[TrustExample, ...], predictions: tuple[TrustPrediction | None, ...]
) -> PredictiveMetrics:
    labeled, estimates = [], []
    for row, prediction in zip(rows, predictions, strict=True):
        if prediction is None or row.weight <= 0:
            continue
        if row.action is not None and prediction.probabilities is not None:
            labeled.append((ACTIONS.index(row.action), prediction.probabilities))
        if row.utility is not None and prediction.utility is not None:
            estimates.append((row.utility - prediction.utility) ** 2)
    if not labeled:
        return PredictiveMetrics(
            action_rows=0,
            utility_rows=len(estimates),
            utility_rmse=sqrt(fmean(estimates)) if estimates else None,
        )
    selected = [
        max(range(3), key=probabilities.__getitem__) for _, probabilities in labeled
    ]
    actual = [action for action, _ in labeled]
    classes = set(selected) | set(actual)
    f1 = []
    bins = [[] for _ in range(10)]
    for index in classes:
        correct = sum(a == p == index for a, p in zip(actual, selected, strict=True))
        f1.append(2 * correct / (selected.count(index) + actual.count(index)))
    for (target, probabilities), predicted in zip(labeled, selected, strict=True):
        confidence = probabilities[predicted]
        bins[min(9, int(confidence * 10))].append((confidence, predicted == target))
    return PredictiveMetrics(
        action_rows=len(labeled),
        utility_rows=len(estimates),
        incorrect_suppressions=sum(
            prediction == ACTIONS.index("suppress") and label == ACTIONS.index("reuse")
            for label, prediction in zip(actual, selected, strict=True)
        ),
        accuracy=fmean(a == p for a, p in zip(actual, selected, strict=True)),
        macro_f1=fmean(f1),
        brier_score=fmean(
            sum((p - (index == label)) ** 2 for index, p in enumerate(probabilities))
            for label, probabilities in labeled
        ),
        expected_calibration_error=sum(
            len(bucket)
            / len(labeled)
            * abs(fmean(p for p, _ in bucket) - fmean(c for _, c in bucket))
            for bucket in bins
            if bucket
        ),
        utility_rmse=sqrt(fmean(estimates)) if estimates else None,
    )


def _model(torch, features: int, hidden: int):
    class MemoryMLP(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.backbone = torch.nn.Sequential(
                torch.nn.Linear(features, hidden),
                torch.nn.ReLU(),
                torch.nn.Linear(hidden, hidden),
                torch.nn.ReLU(),
            )
            self.utility = torch.nn.Linear(hidden, 1)
            self.action = torch.nn.Linear(hidden, len(ACTIONS))

        def forward(self, inputs):
            shared = self.backbone(inputs)
            return self.utility(shared).squeeze(-1).tanh(), self.action(shared)

    return MemoryMLP()


def _device(torch, requested: str) -> str:
    available = torch.backends.mps.is_available()
    if requested == "mps" and not available:
        raise ValueError(
            "Apple Silicon MPS is unavailable in this PyTorch environment."
        )
    return ("mps" if available else "cpu") if requested == "auto" else requested


class TorchPredictor:
    def __init__(self, torch, model, metadata: CheckpointMetadata, device: str) -> None:
        self._torch, self._model, self._device = torch, model.eval(), device
        self.metadata = metadata
        self.embedding_settings = metadata.embedding_settings
        self.identity = state_fingerprint(metadata.model_dump(mode="json"))

    def predict(self, features: TrustFeatures) -> TrustPrediction | None:
        with self._torch.inference_mode():
            inputs = self._torch.tensor(
                [self.metadata.preprocessor.transform(features)],
                dtype=self._torch.float32,
                device=self._device,
            )
            utility, logits = self._model(inputs)
            for index in set(range(len(ACTIONS))) - set(self.metadata.trained_classes):
                logits[:, index] = float("-inf")
            probabilities = (
                tuple(logits.softmax(-1)[0].cpu().tolist())
                if len(self.metadata.trained_classes) >= 2
                else None
            )
            return TrustPrediction(
                utility=utility.item() if self.metadata.utility_trained else None,
                probabilities=probabilities,
            )


def _supervised(rows: tuple[TrustExample, ...]) -> tuple[TrustExample, ...]:
    return tuple(
        row
        for row in rows
        if row.weight > 0 and (row.utility is not None or row.action is not None)
    )


def _tensors(torch, rows, transform, device):
    return (
        torch.tensor(
            [transform.transform(row.features) for row in rows],
            dtype=torch.float32,
            device=device,
        ),
        torch.tensor(
            [row.utility if row.utility is not None else float("nan") for row in rows],
            dtype=torch.float32,
            device=device,
        ),
        torch.tensor(
            [
                ACTIONS.index(row.action) if row.action is not None else -1
                for row in rows
            ],
            device=device,
        ),
        torch.tensor([row.weight for row in rows], dtype=torch.float32, device=device),
    )


def _loss(torch, model, batch, class_weights, config):
    features, utility, action, confidence = batch
    utility_prediction, logits = model(features)
    utility_mask, action_mask = utility.isfinite(), action >= 0
    regression = utility_prediction.sum() * 0
    classification = logits.sum() * 0
    if utility_mask.any():
        w = confidence[utility_mask]
        error = torch.nn.functional.smooth_l1_loss(
            utility_prediction[utility_mask],
            utility[utility_mask],
            reduction="none",
        )
        regression = (w * error).sum() / w.sum()
    if action_mask.any():
        targets = action[action_mask]
        w = confidence[action_mask] * class_weights[targets]
        error = torch.nn.functional.cross_entropy(
            logits[action_mask], targets, reduction="none"
        )
        classification = (w * error).sum() / w.sum()
    return (
        config.utility_loss_weight * regression
        + config.action_loss_weight * classification
    )


def train_trust_policy(
    dataset: TrustDataset, output: Path, config: TrainingConfig | None = None
) -> dict:
    """Run train-only preprocessing and early stopping on a grouped validation split."""
    config = config or TrainingConfig()
    split_groups = [
        {row.group for row in split}
        for split in (dataset.train, dataset.validation, dataset.test)
    ]
    if any(
        a & b for index, a in enumerate(split_groups) for b in split_groups[index + 1 :]
    ):
        raise ValueError("Dataset splits overlap by group.")
    train, validation = _supervised(dataset.train), _supervised(dataset.validation)
    if len(train) < config.min_train_examples or not validation:
        raise ValueError("Insufficient supervised training or validation examples.")
    counts = Counter(
        ACTIONS.index(row.action) for row in train if row.action is not None
    )
    utility_trained = any(row.utility is not None for row in train)
    if not utility_trained and len(counts) < 2:
        raise ValueError(
            "Training requires utility targets or at least two action classes."
        )
    if not any(
        (utility_trained and row.utility is not None)
        or (row.action is not None and ACTIONS.index(row.action) in counts)
        for row in validation
    ):
        raise ValueError("Validation has no targets supported by training.")
    supervised_validation = tuple(
        row.model_copy(
            update={
                "utility": row.utility if utility_trained else None,
                "action": row.action
                if row.action is not None and ACTIONS.index(row.action) in counts
                else None,
            }
        )
        for row in validation
    )
    supervised_validation = _supervised(supervised_validation)
    torch = import_module("torch")
    device = _device(torch, config.device)
    preprocessing = Preprocessing.fit(dataset.train)
    weights = torch.tensor(
        [
            len(train) / (len(counts) * counts[i]) if i in counts else 1.0
            for i in range(len(ACTIONS))
        ],
        dtype=torch.float32,
        device=device,
    )
    with torch.random.fork_rng(devices=[]):
        torch.manual_seed(config.seed)
        model = _model(torch, len(preprocessing.mean), config.hidden_size).to(device)
    optimizer = torch.optim.Adam(model.parameters(), lr=config.learning_rate)
    generator = torch.Generator().manual_seed(config.seed)
    train_tensor = _tensors(torch, train, preprocessing, device)
    validation_tensor = _tensors(torch, supervised_validation, preprocessing, device)
    best = float("inf")
    checkpoint = None
    history = []
    best_epoch = 0
    for epoch in range(1, config.epochs + 1):
        model.train()
        for indices in torch.randperm(len(train), generator=generator).split(
            config.batch_size
        ):
            index = indices.to(device)
            optimizer.zero_grad()
            loss = _loss(
                torch,
                model,
                tuple(tensor[index] for tensor in train_tensor),
                weights,
                config,
            )
            loss.backward()
            optimizer.step()
        model.eval()
        with torch.inference_mode():
            score = _loss(torch, model, validation_tensor, weights, config).item()
        history.append(score)
        if score < best:
            best, best_epoch = score, epoch
            checkpoint = {
                name: tensor.detach().cpu().clone()
                for name, tensor in model.state_dict().items()
            }
        elif epoch - best_epoch >= config.patience:
            break
    if checkpoint is None:
        raise RuntimeError("Training did not produce a finite validation checkpoint.")
    model.load_state_dict(checkpoint)
    fingerprint = state_fingerprint(dataset.model_dump(mode="json"))
    metadata = CheckpointMetadata(
        preprocessor=preprocessing,
        config=config,
        embedding_settings=dataset.embedding_settings,
        dataset_fingerprint=fingerprint,
        trained_classes=tuple(sorted(counts)),
        utility_trained=utility_trained,
    )
    predictor = TorchPredictor(torch, model, metadata, device)
    metrics = {
        "dataset_fingerprint": fingerprint,
        "device": device,
        "best_epoch": best_epoch,
        "validation_loss": history,
        "class_counts": {ACTIONS[i]: count for i, count in counts.items()},
        "validation": _model_metrics(rows=dataset.validation, predictor=predictor),
        "test": _model_metrics(rows=dataset.test, predictor=predictor),
    }
    from driftguard_evals.trust.baselines import (
        InterventionRuleBaseline,
        NeighborBaseline,
    )

    metrics["baselines"] = {
        name: {
            "validation": _model_metrics(dataset.validation, baseline),
            "test": _model_metrics(dataset.test, baseline),
        }
        for name, baseline in {
            "intervention_knn": NeighborBaseline(dataset.train),
            "observational_knn": NeighborBaseline(dataset.train, observational=True),
            "counterfactual_contract_rule": InterventionRuleBaseline(dataset.train),
        }.items()
    }
    _save_training(output, torch, dataset, config, metadata, checkpoint, metrics)
    return metrics


def _model_metrics(rows, predictor):
    return predictive_metrics(
        rows, tuple(predictor.predict(row.features) for row in rows)
    ).model_dump(mode="json")


def _save_training(output, torch, dataset, config, metadata, checkpoint, metrics):
    import json

    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        raise FileExistsError(output)
    with TemporaryDirectory(dir=output.parent) as temporary:
        staged = Path(temporary) / "training"
        staged.mkdir()
        (staged / "dataset.json").write_text(
            dataset.model_dump_json(), encoding="utf-8"
        )
        (staged / "config.json").write_text(config.model_dump_json(), encoding="utf-8")
        (staged / "metrics.json").write_text(
            json.dumps(metrics, allow_nan=False), encoding="utf-8"
        )
        torch.save(
            {"metadata": metadata.model_dump(mode="json"), "weights": checkpoint},
            staged / "checkpoint.pt",
        )
        staged.rename(output)


def load_predictor(
    path: Path, *, device: Literal["cpu", "mps", "auto"] = "cpu"
) -> TorchPredictor | None:
    if not path.is_file():
        return None
    try:
        torch = import_module("torch")
    except ImportError:
        return None
    target = _device(torch, device)
    data = torch.load(path, map_location="cpu", weights_only=True)
    metadata = CheckpointMetadata.model_validate(data["metadata"])
    model = _model(torch, len(metadata.preprocessor.mean), metadata.config.hidden_size)
    model.load_state_dict(data["weights"])
    predictor = TorchPredictor(torch, model.to(target), metadata, target)
    predictor.identity = sha256(path.read_bytes()).hexdigest()
    return predictor


def main() -> None:
    from argparse import ArgumentParser

    parser = ArgumentParser(
        description="Train the optional DriftGuard memory trust model."
    )
    parser.add_argument("dataset", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--config", type=Path)
    args = parser.parse_args()
    config = (
        TrainingConfig.model_validate_json(args.config.read_bytes())
        if args.config
        else TrainingConfig()
    )
    train_trust_policy(
        TrustDataset.model_validate_json(args.dataset.read_bytes()), args.output, config
    )


if __name__ == "__main__":
    main()
