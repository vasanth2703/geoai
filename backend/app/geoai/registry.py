"""Modular GeoAI Model Registry with metadata, schema, and validation disclosures."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass
class GeoAIModelSpec:
    name: str
    version: str
    description: str
    input_requirements: list[str]
    output_schema: dict[str, str]
    validation_info: str
    inference_fn: Callable[..., dict[str, Any]]
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "model_name": self.name,
            "version": self.version,
            "description": self.description,
            "input_requirements": self.input_requirements,
            "output_schema": self.output_schema,
            "validation_info": self.validation_info,
            "metadata": self.metadata,
        }


class GeoAIModelRegistry:
    def __init__(self) -> None:
        self._models: dict[str, GeoAIModelSpec] = {}

    def register(self, spec: GeoAIModelSpec) -> None:
        self._models[spec.name] = spec

    def get(self, name: str) -> GeoAIModelSpec:
        if name not in self._models:
            raise KeyError(f"Unknown GeoAI model: {name}")
        return self._models[name]

    def list_models(self) -> list[dict[str, Any]]:
        return [m.to_public_dict() for m in self._models.values()]


registry = GeoAIModelRegistry()
