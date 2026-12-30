from __future__ import annotations

from typing import Any

import pytest

from active_learning.models.base import OutcomeModelAdapter
from active_learning.models.registry import available_models, create_model_adapter, register_model


class FakeModelAdapter(OutcomeModelAdapter):
    display_name = "Fake model"
    acquisition_name = "Fake global acquisition"
    score_prefix = "FAKE"

    def fit(self, train_x: Any, train_y: Any) -> Any:
        return {"train_x": train_x, "train_y": train_y}

    def posterior_variance(self, model: Any, points: Any) -> Any:
        return None

    def build_acquisition(self, model: Any, integration_points: Any) -> Any:
        return None


def test_default_adapter_is_exact_gp():
    adapter = create_model_adapter({"name": "exact_gp", "options": {"max_fit_iterations": 25}})

    assert adapter.display_name == "Independent exact Gaussian Processes"
    assert adapter.acquisition_name == "qNegIntegratedPosteriorVariance"
    assert adapter.options == {"max_fit_iterations": 25}


def test_registered_model_receives_its_configured_options():
    name = "test_fake_model_adapter"
    register_model(name)(FakeModelAdapter)

    adapter = create_model_adapter({"name": name, "options": {"strength": 2}})

    assert isinstance(adapter, FakeModelAdapter)
    assert adapter.options == {"strength": 2}
    assert name in available_models()


def test_unknown_model_reports_registered_names():
    with pytest.raises(ValueError, match="Could not resolve model"):
        create_model_adapter({"name": "missing_model"})
