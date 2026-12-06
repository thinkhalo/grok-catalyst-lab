"""Build a JSON schema from a dataclass tree.

The live client sends this schema to the xAI Responses API as structured
output. Nested dataclasses, lists, and literal enums are covered because a
trade idea is a small object graph, not a flat row.
"""

from __future__ import annotations

import dataclasses
import types
import typing
from typing import Any


def schema_for(cls: type) -> dict[str, Any]:
    if not dataclasses.is_dataclass(cls):
        raise TypeError(f"{cls!r} is not a dataclass")
    hints = typing.get_type_hints(cls)
    properties: dict[str, Any] = {}
    required: list[str] = []
    for item in dataclasses.fields(cls):
        properties[item.name] = _property(hints.get(item.name, item.type))
        if item.default is dataclasses.MISSING and item.default_factory is dataclasses.MISSING:
            required.append(item.name)
    return {
        "type": "object",
        "properties": properties,
        "required": required,
        "additionalProperties": False,
    }


def _property(annotation: Any) -> dict[str, Any]:
    if dataclasses.is_dataclass(annotation):
        return schema_for(annotation)
    origin = typing.get_origin(annotation)
    args = typing.get_args(annotation)
    if annotation is str:
        return {"type": "string"}
    if annotation is bool:
        return {"type": "boolean"}
    if annotation is int:
        return {"type": "integer"}
    if annotation is float:
        return {"type": "number"}
    if origin is typing.Literal:
        return {"type": "string", "enum": [str(arg) for arg in args]}
    if origin is list:
        item = args[0] if args else str
        return {"type": "array", "items": _property(item)}
    if origin is typing.Union or isinstance(annotation, types.UnionType):
        non_none = [arg for arg in args if arg is not type(None)]
        if len(non_none) == 1:
            prop = _property(non_none[0])
            prop_type = prop.get("type")
            if isinstance(prop_type, str):
                prop["type"] = [prop_type, "null"]
            return prop
    return {"type": "string"}


def append_schema(prompt: str, schema: dict[str, Any]) -> str:
    import json

    return (
        f"{prompt.rstrip()}\n\n"
        "Return only one JSON object. Do not wrap it in markdown.\n"
        "The object must satisfy this schema:\n"
        f"{json.dumps(schema, indent=2)}"
    )
