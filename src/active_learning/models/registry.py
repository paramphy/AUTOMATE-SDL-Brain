from __future__ import annotations

import importlib
from typing import Any, Callable

from .base import OutcomeModelAdapter

ModelFactory = Callable[..., OutcomeModelAdapter]
_MODEL_REGISTRY: dict[str, ModelFactory] = {}


def register_model(name: str):
    """Register a model adapter class/factory under a config name.

    Usage:
        @register_model("my_model")
        class MyModelAdapter(OutcomeModelAdapter):
            ...
    """
    normalized = str(name).strip().lower()
    if not normalized:
        raise ValueError("Model names must be non-empty.")

    def decorator(factory: ModelFactory) -> ModelFactory:
        existing = _MODEL_REGISTRY.get(normalized)
        if existing is not None and existing is not factory:
            raise ValueError(f"A model named '{normalized}' is already registered.")
        _MODEL_REGISTRY[normalized] = factory
        return factory

    return decorator


def available_models() -> tuple[str, ...]:
    """Return the names registered in the current Python process."""
    return tuple(sorted(_MODEL_REGISTRY))


def create_model_adapter(config: dict[str, Any] | str | None = None) -> OutcomeModelAdapter:
    """Create an adapter selected by the model block in config.yaml.

    A plugin can be supplied as either:
      - a module which registers the configured model name; or
      - a fully-qualified module:ClassName reference.
    """
    if isinstance(config, str):
        config = {"name": config}
    settings = dict(config or {})
    name = str(settings.get("name", "exact_gp")).strip().lower()
    plugin = str(settings.get("plugin") or "").strip()
    options = settings.get("options") or {}
    if not isinstance(options, dict):
        raise ValueError("model.options must be a YAML mapping.")

    if plugin and ":" in plugin:
        module_name, symbol_name = plugin.split(":", 1)
        if not module_name or not symbol_name:
            raise ValueError("model.plugin must use 'module:ClassName' syntax.")
        module = importlib.import_module(module_name)
        factory = getattr(module, symbol_name, None)
    else:
        # Import the default adapter so its registration is available, then
        # optionally import a user module that can register additional models.
        importlib.import_module(".exact_gp", package=__package__)
        if plugin:
            importlib.import_module(plugin)
        factory = _MODEL_REGISTRY.get(name)

    if factory is None or not callable(factory):
        available = ", ".join(available_models()) or "(none)"
        raise ValueError(
            f"Could not resolve model '{name}'. Registered models: {available}. "
            "Set model.plugin to a module or module:ClassName to load a custom adapter."
        )

    adapter = factory(options=options)
    required_methods = ("fit", "posterior_variance", "build_acquisition")
    missing = [method for method in required_methods if not callable(getattr(adapter, method, None))]
    if missing:
        raise TypeError(
            f"Model adapter '{name}' is missing required methods: {', '.join(missing)}"
        )
    if not isinstance(getattr(adapter, "display_name", None), str):
        raise TypeError(f"Model adapter '{name}' must define a string display_name.")
    if not isinstance(getattr(adapter, "acquisition_name", None), str):
        raise TypeError(f"Model adapter '{name}' must define a string acquisition_name.")
    if not isinstance(getattr(adapter, "score_prefix", None), str):
        raise TypeError(f"Model adapter '{name}' must define a string score_prefix.")
    return adapter
