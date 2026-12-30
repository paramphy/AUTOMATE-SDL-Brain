from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class OutcomeModelAdapter(ABC):
    """Extension interface for one probabilistic outcome model.

    The engine normalizes input coordinates and standardizes each outcome
    before calling this adapter. Implementations must provide predictive
    variance and an acquisition object compatible with the engine's greedy
    batch loop (callable and exposing set_X_pending).
    """

    display_name = "Custom probabilistic model"
    acquisition_name = "Custom acquisition"
    score_prefix = "acquisition"

    def __init__(self, options: dict[str, Any] | None = None) -> None:
        self.options = dict(options or {})

    @abstractmethod
    def fit(self, train_x: Any, train_y: Any) -> Any:
        """Fit one outcome model and return the fitted model object."""

    @abstractmethod
    def posterior_variance(self, model: Any, points: Any) -> Any:
        """Return predictive variance at the supplied normalized points."""

    @abstractmethod
    def build_acquisition(self, model: Any, integration_points: Any) -> Any:
        """Return a callable acquisition object with set_X_pending(X)."""
