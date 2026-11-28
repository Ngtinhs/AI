from typing import Any

from pydantic import BaseModel


def _make_strict(node: Any) -> None:
    """
    Chuyển JSON Schema của Pydantic sang dạng strict mà Structured Outputs / function calling yêu cầu:
    mọi object đều liệt kê đủ `required` và cấm field lạ; bỏ `default` vì strict mode không hỗ trợ.
    """
    if isinstance(node, dict):
        node.pop("default", None)
        if node.get("type") == "object" and "properties" in node:
            node["required"] = list(node["properties"])
            node["additionalProperties"] = False
        for value in node.values():
            _make_strict(value)
    elif isinstance(node, list):
        for item in node:
            _make_strict(item)


def strict_json_schema(model: type[BaseModel]) -> dict:
    schema = model.model_json_schema()
    # Model không có field: Pydantic không sinh "properties", nhưng strict mode vẫn cần đủ khóa.
    schema.setdefault("properties", {})
    _make_strict(schema)
    return schema


def json_schema_format(model: type[BaseModel]) -> dict:
    """Giá trị cho `text.format` của Responses API."""
    return {"type": "json_schema", "name": model.__name__, "schema": strict_json_schema(model), "strict": True}
