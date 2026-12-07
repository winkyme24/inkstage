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


def figure_card(figure: Figure, cards: list[Entity]) -> EntityContent:
    methods_and_line = f"{figure.methods}\n{figure.line}"[:CARD_TEXT_LIMIT]
    if figure.kind == "character":
        relations: list[Relation] = []
        for tie in figure.ties:
            target = match_card(tie.name, cards)
            if target is not None and target.kind in {"character", "faction"}:
                relations.append(Relation(entity_id=target.id, label=tie.how))
                if len(relations) == CARD_RELATION_LIMIT:
                    break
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
    )
