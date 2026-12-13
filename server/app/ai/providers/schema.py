from typing import Any

# Providers only need the output shape. The tool validates its own constraints
# against the returned answer, regardless of the adapter's capabilities.
LIMITS = frozenset(
    {
        "minItems",
        "maxItems",
        "uniqueItems",
        "minLength",
        "maxLength",
        "minimum",
        "maximum",
        "exclusiveMinimum",
        "exclusiveMaximum",
        "multipleOf",
        "pattern",
        "format",
        "minProperties",
        "maxProperties",
    }
)


def plain_schema(schema: dict[str, Any]) -> dict[str, Any]:
    result = {key: value for key, value in schema.items() if key not in LIMITS}
    for key in ("properties", "$defs"):
        if key in result:
            result[key] = {
                name: plain_schema(node) for name, node in result[key].items()
            }
    for key in ("items", "additionalProperties"):
        if isinstance(result.get(key), dict):
            result[key] = plain_schema(result[key])
    for key in ("allOf", "anyOf", "oneOf", "prefixItems"):
        if key in result:
            result[key] = [plain_schema(node) for node in result[key]]
    return result
