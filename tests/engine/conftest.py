"""Shared fixtures: JSON Schema validators for the four contracts."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

SCHEMAS = Path(__file__).resolve().parents[2] / "schemas"


def _registry() -> Registry:
    resources = []
    for path in SCHEMAS.glob("*.schema.json"):
        doc = json.loads(path.read_text(encoding="utf-8"))
        resource = Resource.from_contents(doc)
        resources += [(doc["$id"], resource), (path.name, resource)]
    return Registry().with_resources(resources)


@pytest.fixture(scope="session")
def validate() -> Callable[[str, object], None]:
    """``validate("observation", obj)`` raises ``ValidationError`` if ``obj`` breaks the schema."""
    registry = _registry()
    validators = {}
    for path in SCHEMAS.glob("*.schema.json"):
        schema = json.loads(path.read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        validators[path.name.removesuffix(".schema.json")] = Draft202012Validator(
            schema, registry=registry
        )

    def check(name: str, instance: object) -> None:
        validators[name].validate(instance)

    return check
