"""Lightweight predictive and observational baselines for comparison."""

from math import dist
from statistics import fmean

from driftguard_evals.trust.records import (
    ACTIONS,
    TrustExample,
    TrustFeatures,
    TrustPrediction,
)
from driftguard_evals.trust.training import Preprocessing


class NeighborBaseline:
    """Predict from pre-execution features, using intervention or observational targets."""

    def __init__(
        self,
        train: tuple[TrustExample, ...],
        *,
        observational: bool = False,
        neighbors: int = 5,
    ) -> None:
        if neighbors < 1:
            raise ValueError("The number of neighbors must be positive.")
        self.preprocessing = Preprocessing.fit(train)
        self.rows = tuple(
            (self.preprocessing.transform(row.features), row)
            for row in train
            if (
                row.observed_success is not None
                if observational
                else row.weight > 0
                and (row.action is not None or row.utility is not None)
            )
        )
        self.observational = observational
        self.neighbors = neighbors
        self.identity = "observational_knn" if observational else "intervention_knn"

    def predict(self, features: TrustFeatures) -> TrustPrediction | None:
        inputs = self.preprocessing.transform(features)
        closest = sorted(self.rows, key=lambda pair: dist(inputs, pair[0]))[
            : self.neighbors
        ]
        if not closest:
            return None
        if self.observational:
            success = fmean(row.observed_success for _, row in closest)
            # Low historical success requests revalidation. It cannot justify suppression.
            return TrustPrediction(
                utility=None, probabilities=(success, 1 - success, 0.0)
            )
        weights = [
            sum(row.weight for _, row in closest if row.action == action)
            for action in ACTIONS
        ]
        utility = [
            (row.utility, row.weight) for _, row in closest if row.utility is not None
        ]
        return TrustPrediction(
            utility=sum(value * weight for value, weight in utility)
            / sum(weight for _, weight in utility)
            if utility
            else None,
            probabilities=tuple(weight / sum(weights) for weight in weights)
            if sum(weights)
            else None,
        )


class InterventionRuleBaseline:
    """Vote by observable contract compatibility using only training pairs."""

    identity = "counterfactual_contract_rule"

    def __init__(self, train: tuple[TrustExample, ...], *, minimum: int = 2) -> None:
        self.minimum = minimum
        self.rows = tuple(
            row for row in train if row.weight > 0 and row.action is not None
        )

    def predict(self, features: TrustFeatures) -> TrustPrediction | None:
        same = [row for row in self.rows if row.features.contract == features.contract]
        if len(same) < self.minimum:
            return None
        masses = [
            sum(row.weight for row in same if row.action == action)
            for action in ACTIONS
        ]
        utility = [row.utility for row in same if row.utility is not None]
        return TrustPrediction(
            utility=fmean(utility) if utility else None,
            probabilities=tuple(mass / sum(masses) for mass in masses),
        )
