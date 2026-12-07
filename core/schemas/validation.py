from __future__ import annotations

import importlib
import json
from functools import cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from pydantic import BaseModel
from referencing import Registry, Resource

SCHEMA_DIR = Path(__file__).resolve().parent / "json"
SCHEMA_NAMES: tuple[str, ...] = tuple(sorted(p.stem for p in SCHEMA_DIR.glob("*.json")))
_DEFS_ONLY = frozenset({"common"})


class SchemaValidationError(ValueError):
    def __init__(self, name: str, errors: list[str]):
        self.name = name
        self.errors = errors
        super().__init__(f"{name}: " + "; ".join(errors))


@cache
def load_schema(name: str) -> dict[str, Any]:
    if name not in SCHEMA_NAMES:
        raise KeyError(f"unknown schema {name!r}")
    return json.loads((SCHEMA_DIR / f"{name}.json").read_text(encoding="utf-8"))


@cache
def registry() -> Registry:
    reg: Registry = Registry()
    for name in SCHEMA_NAMES:
        doc = load_schema(name)
        reg = reg.with_resource(doc["$id"], Resource.from_contents(doc))
    return reg.crawl()


@cache
def validator(name: str) -> Draft202012Validator:
    return Draft202012Validator(load_schema(name), registry=registry())


def _path(err) -> str:
    return "/" + "/".join(str(p) for p in err.absolute_path)


def validate(name: str, instance: Any) -> None:
    errors = sorted(validator(name).iter_errors(instance), key=lambda e: list(e.absolute_path))
    if errors:
        raise SchemaValidationError(name, [f"{_path(e)}: {e.message}" for e in errors])


def is_valid(name: str, instance: Any) -> bool:
    return validator(name).is_valid(instance)


@cache
def model_class(name: str) -> type[BaseModel]:
    if name in _DEFS_ONLY:
        raise KeyError(f"schema {name!r} only defines $defs; import its models directly")
    module = importlib.import_module(f"{__package__}.models.{name}")
    return getattr(module, load_schema(name)["title"])


def parse(name: str, instance: Any) -> BaseModel:
    validate(name, instance)
    return model_class(name).model_validate(instance)


def dump(model: BaseModel) -> dict[str, Any]:
    """Wire form of a model: JSON types, spec field names (aliases), only fields that were set."""
    return model.model_dump(mode="json", by_alias=True, exclude_unset=True)
