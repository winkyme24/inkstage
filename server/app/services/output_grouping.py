from dataclasses import dataclass
from uuid import UUID

from app.services.output_data import (
    Handoff,
    LayoutChange,
    LayoutChangeCode,
    LayoutMark,
    OutputForm,
    ReadingScene,
    Transfer,
)


@dataclass(frozen=True)
class Chapter:
    first: UUID
    name: str
    volume: UUID | None


def included(
    order: list[ReadingScene], marks: dict[UUID, LayoutMark]
) -> list[ReadingScene]:
    return [
        scene
        for scene in order
        if (mark := marks.get(scene.id)) is None or not mark.left_out
    ]


def chapters(
    order: list[ReadingScene],
    marks: dict[UUID, LayoutMark],
    form: OutputForm,
) -> dict[UUID, Chapter]:
    result: dict[UUID, Chapter] = {}
    volume: UUID | None = None
    chapter: Chapter | None = None
    for scene in included(order, marks):
        mark = marks.get(scene.id, LayoutMark(scene_id=scene.id))
        if mark.start == "volume":
            volume = scene.id
        if (
            chapter is None
            or mark.start in {"chapter", "volume"}
            or (form == "novel" and mark.start is None)
        ):
            chapter = Chapter(
                scene.id, mark.heading or mark.title or scene.title, volume
            )
        result[scene.id] = chapter
    return result


def neighbors(order: list[UUID], identifier: UUID) -> tuple[UUID | None, UUID | None]:
    index = order.index(identifier)
    return (
        order[index - 1] if index else None,
        order[index + 1] if index + 1 < len(order) else None,
    )


def revise_grouping(
    form: OutputForm,
    scene_id: UUID,
    before: list[ReadingScene],
    after: list[ReadingScene],
    marks: dict[UUID, LayoutMark],
    history: dict[UUID, Handoff],
    *,
    left_out: bool | None = None,
) -> list[LayoutChange]:
    old_marks = marks.copy()
    old_order = [scene.id for scene in included(before, old_marks)]
    old_groups = chapters(before, old_marks, form)
    original = old_marks.get(scene_id, LayoutMark(scene_id=scene_id))
    if left_out is not None:
        marks[scene_id] = original.model_copy(update={"left_out": left_out})
    new_order = [scene.id for scene in included(after, marks)]
    if old_order == new_order:
        return []
    old = old_groups.get(scene_id)
    prior = neighbors(old_order, scene_id) if old else (None, None)
    placed = scene_id in new_order
    left, right = neighbors(new_order, scene_id) if placed else (None, None)
    titles = {scene.id: scene.title for scene in [*before, *after]}
    notices: list[LayoutChange] = []

    def volume_title(identifier: UUID | None) -> str | None:
        if identifier is None:
            return None
        mark = marks.get(identifier) or old_marks.get(identifier)
        return (
            mark.volume_heading or mark.volume_title or titles.get(identifier)
            if mark
            else titles.get(identifier)
        )

    def announce(
        code: LayoutChangeCode,
        leader: UUID | None = None,
        chapter: str | None = None,
        volume: str | None = None,
        *,
        previous: UUID | None = None,
    ) -> None:
        notices.append(
            LayoutChange(
                form=form,
                code=code,
                scene_id=scene_id,
                other_scene_id=leader,
                previous_scene_id=previous,
                chapter=chapter,
                volume=volume,
            )
        )

    def finish(aliases: dict[UUID, UUID]) -> list[LayoutChange]:
        reported: set[UUID] = set()
        for identifier, chapter in chapters(after, marks, form).items():
            old_chapter = old_groups.get(identifier)
            if (
                identifier == scene_id
                or old_chapter is None
                or chapter.first in reported
            ):
                continue
            volume = chapter.volume
            original_volume = (
                aliases.get(volume, volume) if volume is not None else None
            )
            if original_volume != old_chapter.volume:
                reported.add(chapter.first)
                notices.append(
                    LayoutChange(
                        form=form,
                        code="volume_changed",
                        scene_id=chapter.first,
                        other_scene_id=volume,
                        chapter=chapter.name,
                        volume=volume_title(volume),
                    )
                )
        return notices

    remembered = history.get(scene_id)
    original_place = remembered is not None and (
        (left, right) == (remembered.left, remembered.right)
        or (right is not None and right == remembered.right)
    )
    if placed and remembered is not None and (not old or original_place):
        del history[scene_id]
        if (original_place or not remembered.transfers) and all(
            marks.get(item.after.scene_id) == item.after
            for item in remembered.transfers
        ):
            for item in remembered.transfers:
                target = item.after.scene_id
                if item.before is None:
                    marks.pop(target, None)
                else:
                    marks[target] = item.before
            marks[scene_id] = remembered.original.model_copy(update={"left_out": False})
            restored = chapters(after, marks, form)[scene_id]
            if remembered.chapter:
                announce("chapter_restored", scene_id, restored.name)
            if remembered.volume:
                announce(
                    "volume_restored", scene_id, restored.name, volume_title(scene_id)
                )
            volume_holder = next(
                (
                    item.after.scene_id
                    for item in remembered.transfers
                    if item.after.start == "volume"
                ),
                None,
            )
            restored_from = (
                {scene_id: volume_holder} if volume_holder is not None else {}
            )
            return finish(restored_from)
        # Leave the edited holder alone and use the receiving chapter or volume.
        remembered_mark = remembered.original
        if remembered.chapter:
            marks[scene_id] = LayoutMark(
                scene_id=scene_id, start="join" if left else "chapter"
            )
        else:
            marks[scene_id] = remembered_mark.model_copy(
                update={
                    "start": "chapter",
                    "left_out": False,
                    "volume_heading": None,
                    "volume_title": None,
                    "volume_numbered": None,
                }
            )
        receiving = chapters(after, marks, form)[scene_id]
        announce(
            "chapter_changed" if remembered.chapter else "volume_changed",
            receiving.first,
            receiving.name,
            volume_title(receiving.volume),
        )
        return finish({})

    transfers: list[Transfer] = []

    def transfer(identifier: UUID, **updates: object) -> None:
        previous = marks.get(identifier)
        mark = (previous or LayoutMark(scene_id=identifier)).model_copy(update=updates)
        marks[identifier] = mark
        transfers.append(Transfer(before=previous, after=mark))

    same_chapter = old is not None and ((left, right) == prior)
    old_volume = old.volume if old else None
    chapter_transferred = volume_transferred = empty_volume = False
    if (
        old
        and old.first == scene_id
        and not same_chapter
        and (form == "novel" or original.start in {"chapter", "volume"})
    ):
        following = [
            value
            for value in old_order
            if value != scene_id and old_groups[value] == old
        ]
        if following:
            copied = original.model_dump(exclude={"scene_id", "left_out"})
            copied["start"] = "volume" if old_volume == scene_id else "chapter"
            if original.heading is None and original.title is None:
                copied["title"] = old.name
            if old_volume == scene_id and not (
                original.volume_heading or original.volume_title
            ):
                copied["volume_title"] = titles[scene_id]
            transfer(following[0], **copied)
            chapter_transferred = True
            volume_transferred = old_volume == scene_id
            announce(
                "chapter_transferred", following[0], old.name, volume_title(old_volume)
            )
        elif old_volume == scene_id:
            next_chapter = next(
                (
                    item
                    for item in old_groups.values()
                    if item.volume == scene_id and item.first != scene_id
                ),
                None,
            )
            if next_chapter is not None:
                transfer(
                    next_chapter.first,
                    start="volume",
                    volume_heading=original.volume_heading,
                    volume_title=original.volume_title
                    or (titles[scene_id] if original.volume_heading is None else None),
                    volume_numbered=original.volume_numbered,
                )
                volume_transferred = True
                announce(
                    "volume_transferred",
                    next_chapter.first,
                    next_chapter.name,
                    volume_title(next_chapter.first),
                )
            else:
                empty_volume = True
                announce("volume_empty", scene_id, old.name, volume_title(scene_id))

    if placed and chapter_transferred:
        marks[scene_id] = LayoutMark(scene_id=scene_id)
    elif placed and volume_transferred:
        marks[scene_id] = original.model_copy(
            update={
                "start": "chapter",
                "volume_heading": None,
                "volume_title": None,
                "volume_numbered": None,
            }
        )
    if (transfers or empty_volume) and scene_id not in history:
        history[scene_id] = Handoff(
            original=original,
            left=prior[0],
            right=prior[1],
            transfers=transfers,
            chapter=chapter_transferred,
            volume=volume_transferred or empty_volume,
        )

    if placed:
        preceding = old_groups.get(left) if left is not None else None
        succeeding = old_groups.get(right) if right is not None else None
        inside = preceding is not None and preceding == succeeding
        joined = original.start in {"join", "continue"}
        if inside or (joined and not (empty_volume or volume_transferred)):
            mark = marks.get(scene_id, LayoutMark(scene_id=scene_id))
            start = "join" if left is not None else "chapter"
            if mark.start != "continue" or left != prior[0]:
                marks[scene_id] = mark.model_copy(update={"start": start})
            result = chapters(after, marks, form)[scene_id]
            if inside and preceding != old:
                announce("scene_joined", result.first, result.name)
            elif (
                joined
                and not same_chapter
                and (old is None or old.first != result.first)
            ):
                announce("chapter_changed", result.first, result.name)
        elif old and old.first == scene_id and not empty_volume:
            destination = preceding.volume if preceding else None
            if old_volume != destination and (
                not chapter_transferred or volume_transferred
            ):
                announce("volume_changed", left, old.name, volume_title(destination))

    old_previous = dict(zip(old_order, [None, *old_order], strict=False))
    new_previous = dict(zip(new_order, [None, *new_order], strict=False))
    for identifier in new_order:
        previous = old_marks.get(identifier)
        if previous is None or previous.start != "continue":
            continue
        if identifier not in old_groups or identifier not in marks:
            continue
        old_left = old_previous[identifier]
        new_left = new_previous[identifier]
        if old_left == new_left or marks[identifier].start not in {"continue", "join"}:
            continue
        marks[identifier] = marks[identifier].model_copy(update={"start": "join"})
        group = chapters(after, marks, form)[identifier]
        announce(
            "break_added",
            identifier,
            group.name,
            volume_title(group.volume),
            previous=new_left,
        )
    return finish(
        {
            item.after.scene_id: scene_id
            for item in transfers
            if item.after.start == "volume"
        }
    )
