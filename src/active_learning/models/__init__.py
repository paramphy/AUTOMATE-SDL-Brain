"""Pluggable outcome-model adapters for the active-learning engine."""

from .base import OutcomeModelAdapter
from .registry import available_models, create_model_adapter, register_model

__all__ = [
    "OutcomeModelAdapter",
    "available_models",
    "create_model_adapter",
    "register_model",
]
