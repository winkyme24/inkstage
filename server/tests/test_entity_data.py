from typing import Any

import pytest
from pydantic import ValidationError

from app.services.entity_data import EntityKind, parse_data

FIELDS: dict[EntityKind, dict[str, tuple[tuple[str, ...], int]]] = {
    "character": {
        **{
            key: (("persona", key), 2000)
            for key in (
                "role",
                "temperament",
                "goals",
                "appearance",
                "voice",
                "background",
            )
        },
        **{key: (("true_self", key), 2000) for key in ("identity", "motive", "hides")},
    },
    "place": {key: ((key,), 2000) for key in ("description", "atmosphere")},
    "faction": {
        key: ((key,), 2000)
        for key in ("description", "livelihood", "practice", "structure")
    },
    "item": {key: ((key,), 2000) for key in ("description", "significance")},
    "lore": {"content": (("content",), 8000)},
}


def nested(path: tuple[str, ...], value: Any) -> dict[str, object]:
    result: dict[str, object] = {path[-1]: value}
    for key in reversed(path[:-1]):
        result = {key: result}
    return result


@pytest.mark.parametrize("kind", FIELDS)
def test_each_card_validates_text_fields_and_extensions(kind: EntityKind) -> None:
    for path, limit in FIELDS[kind].values():
        parse_data(kind, nested(path, "x" * limit))
        for value in (35, "x" * (limit + 1)):
            with pytest.raises(ValidationError) as rejected:
                parse_data(kind, nested(path, value))
            assert rejected.value.errors()[0]["loc"] == path
    assert parse_data(
        kind, {"extra_fields": {str(i): "x" * 2000 for i in range(30)}}
    ).extra_fields
    for field, bad in (
        ("unknown", "sample"),
        ("schema_version", True),
        ("schema_version", 0),
        ("extra_fields", []),
        ("extra_fields", {"a": 35}),
        ("extra_fields", {"a": "x" * 2001}),
        ("extra_fields", {str(i): "x" for i in range(31)}),
    ):
        with pytest.raises(ValidationError):
            parse_data(kind, {field: bad})


@pytest.mark.parametrize(
    ("kind", "payload"),
    [
        ("character", {"persona": {"other": "X"}}),
        ("character", {"true_self": []}),
        ("character", {"true_self": {"other": "X"}}),
        ("character", {"relations": [{}] * 51}),
        ("character", {"relations": 3}),
        ("character", {"relations": [{"entity_id": "bad", "label": "Sample"}]}),
        (
            "character",
            {
                "relations": [
                    {"entity_id": "00000000-0000-0000-0000-000000000001", "label": 2}
                ]
            },
        ),
        (
            "character",
            {
                "relations": [
                    {
                        "entity_id": "00000000-0000-0000-0000-000000000001",
                        "label": "x" * 2001,
                    }
                ]
            },
        ),
        ("place", {"parent_place_id": 3}),
        ("item", {"initial_holder_id": "bad"}),
    ],
)
def test_card_references_and_nested_shapes(
    kind: EntityKind, payload: dict[str, object]
) -> None:
    with pytest.raises(ValidationError):
        parse_data(kind, payload)


def test_version_zero_upgrade_does_not_mutate_storage() -> None:
    old: dict[str, object] = {"schema_version": 0, "description": "Invented"}
    upgraded = parse_data("place", old, from_storage=True)
    assert upgraded.schema_version == 1
    assert upgraded.model_dump()["description"] == "Invented"
    assert old["schema_version"] == 0


def test_extra_field_text_validation_preserves_stored_data() -> None:
    for malformed in ({"a" * 101: "sample"}, {"key\x00": "sample"}, {"key": "\x01"}):
        payload = {"extra_fields": malformed}
        with pytest.raises(ValidationError):
            parse_data("character", payload)
        stored = parse_data("character", payload, from_storage=True)
        assert stored.extra_fields == malformed
    assert parse_data("character", {"extra_fields": {"a" * 100: "\t\n\r"}}).extra_fields
