# Adding or replacing an outcome model

The active-learning scheduler is intentionally independent of model implementation. It handles CSV reading, candidate filtering, rolling batches, result reconciliation, and status/history files. A model adapter handles only fitting, uncertainty, and candidate scoring.

## 1. Adapter contract

Create a Python class that subclasses `OutcomeModelAdapter` and implements:

- `fit(train_x, train_y)`: fit one outcome model and return the fitted model object. Inputs are normalized to [0, 1]; targets are standardized independently for each outcome.
- `posterior_variance(model, points)`: return the predictive variance at the supplied normalized points. The engine uses this to calculate global posterior uncertainty.
- `build_acquisition(model, integration_points)`: return a callable acquisition object with a `set_X_pending(X)` method. The engine uses it to score candidates and condition later picks in each batch on earlier picks.

Set `display_name`, `acquisition_name`, and `score_prefix` on the class. `options` from `config.yaml` is passed to the class constructor.

The current engine's global uncertainty workflow needs a model that can provide predictive uncertainty. A deterministic model without a calibrated variance estimate cannot be used for this workflow unchanged.

## 2. Register a model inside this project

Create a module under `src/active_learning/models/`, for example `my_model.py`:

```python
from typing import Any

from active_learning.models.base import OutcomeModelAdapter
from active_learning.models.registry import register_model


@register_model("my_model")
class MyModelAdapter(OutcomeModelAdapter):
    display_name = "My probabilistic model"
    acquisition_name = "My global uncertainty acquisition"
    score_prefix = "MYACQ"

    def fit(self, train_x: Any, train_y: Any) -> Any:
        # Fit your model using normalized inputs and standardized targets.
        # Return the fitted model instance.
        raise NotImplementedError

    def posterior_variance(self, model: Any, points: Any) -> Any:
        # Return a torch tensor of predictive variances, one per point.
        raise NotImplementedError

    def build_acquisition(self, model: Any, integration_points: Any) -> Any:
        # Return a callable acquisition that accepts candidate batches.
        # It must provide set_X_pending(X) for greedy batch selection.
        raise NotImplementedError
```

Then import your module before model creation, or configure `model.plugin` to import that module. The plugin module registers the name using the decorator.

## 3. Load an external adapter

A custom adapter can also live in an installed Python package or another importable module. Use a fully-qualified class reference:

```yaml
model:
  name: my_model
  plugin: my_lab_models.active_learning:MyModelAdapter
  options:
    kernel: matern
    lengthscale: 0.25
```

The class must subclass `OutcomeModelAdapter` (or provide the same methods and metadata) and accept an `options` mapping in its constructor. The `plugin` module/class is loaded only by the local Python worker; no frontend changes are required.

Alternatively, set `plugin: my_lab_models.active_learning` and have that module register `name: my_model` with `register_model`.

## 4. Keep model-specific settings out of the scheduler

Put parameters specific to your implementation under `model.options`. Do not add model-specific branches to the campaign data reader, rolling-batch scheduler, or dashboard API. If the acquisition algorithm changes, implement it in `build_acquisition` and give it a meaningful `acquisition_name`.

The built-in `exact_gp` adapter is the reference implementation and preserves the current independent exact-GP + qNIPV behavior.
