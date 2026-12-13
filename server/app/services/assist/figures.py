from uuid import UUID

from app.db.models import Entity
from app.services.assist.tools import Figure
from app.services.entity_data import (
    CharacterData,
    EntityContent,
    FactionData,
    Persona,
    Relation,
)

CARD_TEXT_LIMIT = 2000
CARD_RELATION_LIMIT = 50


def match_card(name: str, cards: list[Entity]) -> Entity | None:
    matches = [card for card in cards if card.name == name]
    if not matches:
        matches = [card for card in cards if name in card.aliases]
    return matches[0] if len(matches) == 1 else None


def figure_card(
    figure: Figure, cards: list[Entity]
) -> tuple[EntityContent, list[str | None]]:
    methods_and_line = f"{figure.methods}\n{figure.line}"[:CARD_TEXT_LIMIT]
    targets: list[str | None] = []
    if figure.kind == "character":
        relations: list[Relation] = []
        for tie in figure.ties:
            target = match_card(tie.name, cards)
            if (
                len(relations) < CARD_RELATION_LIMIT
                and target is not None
                and target.kind in {"character", "faction"}
            ):
                relations.append(Relation(entity_id=target.id, label=tie.how))
                targets.append(str(target.id))
            else:
                targets.append(None)
        data: CharacterData | FactionData = CharacterData(
            persona=Persona(
                role=figure.who,
                goals=figure.wants,
                temperament=methods_and_line,
                background=figure.own_logic,
            ),
            relations=relations,
        )
    else:
        data = FactionData(
            description=f"{figure.who}\n{figure.wants}\n{figure.own_logic}"[
                :CARD_TEXT_LIMIT
            ],
            practice=methods_and_line,
        )
    return EntityContent(
        kind=figure.kind,
        name=figure.name,
        summary=figure.who,
        data=data.model_dump(mode="json", exclude_none=True),
    ), targets


def figure_relations(content: dict[str, object]) -> list[dict[str, object]]:
    cards = content.get("cards")
    if not isinstance(cards, list) or not cards or not isinstance(cards[0], dict):
        return []
    data = cards[0].get("data")
    if not isinstance(data, dict) or not isinstance(data.get("relations"), list):
        return []
    return [value for value in data["relations"] if isinstance(value, dict)]


def describe_figure_ties(
    content: dict[str, object], live: dict[str, Entity]
) -> dict[str, object]:
    relations = figure_relations(content)
    ties = content.get("ties")
    if not isinstance(ties, list):
        return content
    stored_targets = content.get("tie_targets")
    kept = []
    descriptions = []
    remaining = relations.copy()
    for index, tie in enumerate(ties):
        if not isinstance(tie, dict):
            continue
        target_id = (
            stored_targets[index]
            if isinstance(stored_targets, list) and index < len(stored_targets)
            else None
        )
        matched = None
        for relation in remaining:
            identifier = relation.get("entity_id")
            target = live.get(identifier) if isinstance(identifier, str) else None
            if target is None or tie.get("how") != relation.get("label"):
                continue
            if identifier == target_id or (
                not isinstance(stored_targets, list)
                and tie.get("name") in [target.name, *target.aliases]
            ):
                matched = relation
                break
        if matched is not None:
            remaining.remove(matched)
            kept.append(matched)
        descriptions.append({**tie, "written": matched is not None})
    result = {key: value for key, value in content.items() if key != "tie_targets"}
    result["ties"] = descriptions
    cards = content.get("cards")
    if relations and isinstance(cards, list):
        card = cards[0]
        result["cards"] = [{**card, "data": {**card["data"], "relations": kept}}]
    return result


def figure_relation_ids(content: dict[str, object]) -> set[UUID]:
    return {
        UUID(identifier)
        for relation in figure_relations(content)
        if isinstance(identifier := relation.get("entity_id"), str)
    }
