from __future__ import annotations

from typing import Any

from .base import OutcomeModelAdapter
from .registry import register_model


@register_model("exact_gp")
class ExactGPAdapter(OutcomeModelAdapter):
    """Default BoTorch exact GP adapter used by the first workbench version."""

    display_name = "Independent exact Gaussian Processes"
    acquisition_name = "qNegIntegratedPosteriorVariance"
    score_prefix = "qNIPV"

    def fit(self, train_x: Any, train_y: Any) -> Any:
        import torch
        from botorch.fit import fit_gpytorch_mll
        from botorch.models import SingleTaskGP
        from gpytorch.mlls import ExactMarginalLogLikelihood

        max_iterations = int(self.options.get("max_fit_iterations", 100))
        if max_iterations < 1:
            raise ValueError("model.options.max_fit_iterations must be at least 1.")

        model = SingleTaskGP(train_X=train_x, train_Y=train_y)
        marginal_log_likelihood = ExactMarginalLogLikelihood(model.likelihood, model)
        fit_gpytorch_mll(
            marginal_log_likelihood,
            optimizer_kwargs={"options": {"maxiter": max_iterations}},
        )
        model.eval()
        model.likelihood.eval()
        return model

    def posterior_variance(self, model: Any, points: Any) -> Any:
        import torch

        with torch.no_grad():
            return model.posterior(points).variance

    def build_acquisition(self, model: Any, integration_points: Any) -> Any:
        from botorch.acquisition.active_learning import qNegIntegratedPosteriorVariance

        return qNegIntegratedPosteriorVariance(
            model=model,
            mc_points=integration_points,
        )
