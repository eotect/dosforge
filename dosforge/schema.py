"""JSON-Schema validation infrastructure (contract §15: schema-first).

Deliberately small validator supporting the keyword subset used by the
three contract schemas: type, required, properties, additionalProperties,
enum, pattern, items, minItems, minLength, minimum, $id/$schema/title
(ignored). Unknown fields in documents are always allowed (§4.3) unless a
schema says additionalProperties: false, which none do.

If a document fails validation, errors are returned as a list of
"field: reason" strings; loaders turn them into CRODEV-CFG-0xx errors.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from dosforge.errors import CrodevError

SCHEMA_DIR = Path(__file__).resolve().parent / "schema"

TYPE_MAP: dict[str, tuple[type, ...]] = {
    "object": (dict,),
    "array": (list,),
    "string": (str,),
    "integer": (int,),
    "number": (int, float),
    "boolean": (bool,),
    "null": (type(None),),
}


def load_schema(name: str) -> dict[str, Any]:
    """Load one of the bundled schemas, e.g. load_schema("crodev-2.0.json")."""
    path = SCHEMA_DIR / name
    if not path.is_file():
        raise CrodevError("CFG", 10, f"schema not found: {name}", file=str(path),
                          hint="schema files live in schema/ and are part of the distribution")
    return json.loads(path.read_text(encoding="utf-8"))


def _check_type(value: Any, expected: str, path: str, errors: list[str]) -> bool:
    types = TYPE_MAP[expected]
    # bool is a subclass of int — exclude it where an integer/number is expected
    if isinstance(value, bool) and expected in ("integer", "number"):
        errors.append(f"{path}: expected {expected}, got boolean")
        return False
    if not isinstance(value, types):
        got = type(value).__name__
        errors.append(f"{path}: expected {expected}, got {got}")
        return False
    return True


def _validate(value: Any, schema: dict[str, Any], path: str, errors: list[str]) -> None:
    t = schema.get("type")
    # tolerate JSON-Schema union types like ["string", "object"]
    if isinstance(t, list):
        for t_single in t:
            trial: list[str] = []
            _check_type(value, t_single, path, trial)
            if not trial:
                break
        else:
            errors.append(f"{path}: expected one of {t}, got {type(value).__name__}")
            return
    elif t and not _check_type(value, t, path, errors):
        return

    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: {value!r} not in enum {schema['enum']}")
    if "pattern" in schema and isinstance(value, str) and not re.search(schema["pattern"], value):
        errors.append(f"{path}: {value!r} does not match pattern {schema['pattern']!r}")
    if "minLength" in schema and isinstance(value, str) and len(value) < schema["minLength"]:
        errors.append(f"{path}: shorter than minLength {schema['minLength']}")
    if "minimum" in schema and isinstance(value, (int, float)) and not isinstance(value, bool):
        if value < schema["minimum"]:
            errors.append(f"{path}: {value} < minimum {schema['minimum']}")
    if "minItems" in schema and isinstance(value, list) and len(value) < schema["minItems"]:
        errors.append(f"{path}: needs at least {schema['minItems']} items")

    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                errors.append(f"{path}.{key}: required field missing")
        props = schema.get("properties", {})
        for key, sub in value.items():
            if key in props:
                _validate(sub, props[key], f"{path}.{key}" if path else key, errors)
            elif isinstance(schema.get("additionalProperties"), dict):
                _validate(sub, schema["additionalProperties"], f"{path}.{key}" if path else key, errors)

    if isinstance(value, list) and isinstance(schema.get("items"), dict):
        for i, item in enumerate(value):
            _validate(item, schema["items"], f"{path}[{i}]", errors)


def validate(doc: dict[str, Any], schema: dict[str, Any]) -> list[str]:
    """Validate doc against schema; return list of human-readable error strings ([] = valid)."""
    errors: list[str] = []
    _validate(doc, schema, "", errors)
    return errors
