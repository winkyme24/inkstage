from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    ValidationInfo,
    field_validator,
)

from app.core.errors import AppError
from app.core.user_text import STORED_TEXT, UserJsonObject, UserText
from app.db.models.entities import Entity

type EntityKind = Literal["character", "place", "faction", "item", "lore"]
type Provenance = Literal["historical", "extrapolated", "invented", "artistic_licence"]
type ShortText = Annotated[UserText, Field(min_length=1, max_length=200)]
type CardText = Annotated[UserText, Field(max_length=2000)]
type Note = Annotated[UserText, Field(max_length=500)]


def validate_extra_field_key(value: str, info: ValidationInfo) -> str:
    if info.context is not STORED_TEXT and len(value) > 100:
        raise ValueError("Extra field names must be at most 100 characters")
    return value


type ExtraFieldKey = Annotated[UserText, AfterValidator(validate_extra_field_key)]


class StrictFields(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CardData(StrictFields):
    schema_version: Literal[1] = 1
    extra_fields: dict[ExtraFieldKey, CardText] = Field(
        default_factory=dict, max_length=30
    )

    @field_validator("schema_version", mode="before")
    @classmethod
    def strict_version(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("Expected an integer schema version")
        return value


class Persona(StrictFields):
    role: CardText | None = None
    temperament: CardText | None = None
    goals: CardText | None = None
    appearance: CardText | None = None
    voice: CardText | None = None
    background: CardText | None = None


class TrueSelf(StrictFields):
    identity: CardText | None = None
    motive: CardText | None = None
    hides: CardText | None = None


class Relation(StrictFields):
    entity_id: UUID
    label: CardText


class CharacterData(CardData):
    persona: Persona = Field(default_factory=Persona)
    true_self: TrueSelf | None = None
    relations: list[Relation] = Field(default_factory=list, max_length=50)


class PlaceData(CardData):
    description: CardText | None = None
    atmosphere: CardText | None = None
    parent_place_id: UUID | None = None


class FactionData(CardData):
    description: CardText | None = None
    livelihood: CardText | None = None
    practice: CardText | None = None
    structure: CardText | None = None


class ItemData(CardData):
    description: CardText | None = None
    significance: CardText | None = None
    initial_holder_id: UUID | None = None


class LoreData(CardData):
    content: Annotated[UserText, Field(max_length=8000)] | None = None


type EntityData = CharacterData | PlaceData | FactionData | ItemData | LoreData

MODELS: dict[EntityKind, type[EntityData]] = {
    "character": CharacterData,
    "place": PlaceData,
    "faction": FactionData,
    "item": ItemData,
    "lore": LoreData,
}


def parse_data(
    kind: EntityKind, payload: dict[str, object], *, from_storage: bool = False
) -> EntityData:
    if from_storage:
        version = payload.get("schema_version", 0)
        if type(version) is int and version == 0:
            payload = {**payload, "schema_version": 1}
    return MODELS[kind].model_validate(
        payload, context=STORED_TEXT if from_storage else None
    )


def character_brief(entity: Entity, viewer: str) -> CharacterData:
    if viewer not in {"author", "writer", "reviewer"}:
        raise ValueError("Unsupported character brief viewer")
    if entity.kind != "character":
        raise ValueError("Expected a character entity")
    brief = parse_data("character", entity.data, from_storage=True)
    assert isinstance(brief, CharacterData)
    return brief


class Citation(StrictFields):
    title: ShortText
    locator: CardText | None = None
    # Citations are author-provided strings and are never fetched.
    url: (
        Annotated[UserText, Field(max_length=2048, pattern=r"^https?://[^\s]+$")] | None
    ) = None


type AliasList = Annotated[list[ShortText], Field(max_length=20)]
type SourceList = Annotated[list[Citation], Field(max_length=20)]
type RevisionNumber = Annotated[int, Field(strict=True, ge=1, le=2**31 - 1)]


class EntityContent(StrictFields):
    kind: EntityKind
    name: ShortText
    aliases: AliasList = Field(default_factory=list)
    summary: CardText | None = None
    data: UserJsonObject = Field(default_factory=dict)
    provenance: Provenance | None = None
    sources: SourceList = Field(default_factory=list)
    secret: Annotated[bool, Field(strict=True)] = False

    @field_validator("aliases")
    @classmethod
    def unique_aliases(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("Aliases must be unique")
        return value

    def validated_data(self, *, from_storage: bool = False) -> EntityData:
        if self.kind == "lore":
            if self.provenance is None:
                raise invalid_field("body.provenance", "missing")
        else:
            for field in ("provenance", "sources", "secret"):
                if getattr(self, field):
                    raise invalid_field(f"body.{field}", "lore_only")
        try:
            return parse_data(self.kind, self.data, from_storage=from_storage)
        except ValidationError as exc:
            raise entity_validation_error(exc, "body.data") from None


def entity_validation_error(exc: ValidationError, prefix: str) -> AppError:
    # Match the application's validation envelope without echoing inputs.
    fields = []
    for error in exc.errors():
        location = error["loc"]
        if location[:1] == ("extra_fields",):
            # Map keys are user content and must not appear in errors.
            location = ("extra_fields",)
        if error["type"] == "extra_forbidden" and location != ("extra_fields",):
            location = location[:-1]
        fields.append(
            {
                "field": ".".join((prefix, *(str(p) for p in location))),
                "type": error["type"],
            }
        )
    return AppError("validation_failed", 422, {"errors": fields})


def invalid_field(field: str, code: str) -> AppError:
    return AppError(
        "validation_failed", 422, {"errors": [{"field": field, "type": code}]}
    )
