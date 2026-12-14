from dataclasses import dataclass
from uuid import UUID

from app.services.output_data import (
    ActRecord,
    ImportNeighbour,
    ImportRestore,
    LayoutAct,
    LayoutChange,
    LayoutChangeCode,
    LayoutMark,
    MarkChange,
    Neighbours,
    OutputForm,
    ReadingScene,
)

REVERSE_ACT: dict[LayoutAct, LayoutAct] = {
    "create": "delete",
    "move": "move",
    "delete": "restore",
    "restore": "delete",
    "leave_out": "bring_back",
    "bring_back": "leave_out",
}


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
        mark = marks.get(scene.id)
        start = mark.start if mark is not None else None
        if start == "volume":
            volume = scene.id
        if (
            chapter is None
            or start in {"chapter", "volume"}
            or (form == "novel" and start is None)
        ):
            heading = (mark.heading or mark.title) if mark else None
            chapter = Chapter(scene.id, heading or scene.title, volume)
        result[scene.id] = chapter
    return result


def _neighbours(order: list[UUID], identifier: UUID) -> Neighbours | None:
    if identifier not in order:
        return None
    index = order.index(identifier)
    return Neighbours(
        left=order[index - 1] if index else None,
        right=order[index + 1] if index + 1 < len(order) else None,
    )


def _volume_name(
    identifier: UUID | None, marks: dict[UUID, LayoutMark], titles: dict[UUID, str]
) -> str | None:
    if identifier is None:
        return None
    mark = marks.get(identifier)
    if mark is not None and (heading := mark.volume_heading or mark.volume_title):
        return heading
    return titles.get(identifier)


def _apply_mark(
    marks: dict[UUID, LayoutMark], identifier: UUID, mark: LayoutMark | None
) -> None:
    if mark is None:
        marks.pop(identifier, None)
    else:
        marks[identifier] = mark


def import_offer_notice(
    mark: LayoutMark, scene_title: str, leader: UUID | None = None
) -> LayoutChange:
    return LayoutChange(
        form="novel",
        code="import_start_available",
        scene_id=mark.scene_id,
        scene_title=scene_title,
        other_scene_id=leader,
        chapter=mark.heading or mark.title,
        volume=mark.volume_heading or mark.volume_title,
        original_mark=mark if mark.start in {"chapter", "volume"} else None,
    )


def _positions(order: list[UUID]) -> dict[UUID, Neighbours]:
    return {
        identifier: Neighbours(
            left=order[index - 1] if index else None,
            right=order[index + 1] if index + 1 < len(order) else None,
        )
        for index, identifier in enumerate(order)
    }


def record_import_deletions(
    before: list[ReadingScene],
    removed: set[UUID],
    original: dict[UUID, LayoutMark],
    remaining: dict[UUID, LayoutMark],
    records: dict[UUID, ActRecord],
) -> list[LayoutChange]:
    order = [scene.id for scene in included(before, original)]
    titles = {scene.id: scene.title for scene in before}
    positions = _positions(order)
    groups = chapters(before, original, "novel")
    changes: dict[UUID, list[MarkChange]] = {}
    breaks: list[UUID] = []
    for identifier, position in positions.items():
        left = position.left
        mark = remaining.get(identifier)
        if (
            left is not None
            and left in removed
            and mark is not None
            and mark.start == "continue"
        ):
            updated = mark.model_copy(update={"start": "join"})
            remaining[identifier] = updated
            changes.setdefault(left, []).append(
                MarkChange(scene_id=identifier, before=mark, after=updated)
            )
            breaks.append(identifier)

    def guard(identifier: UUID | None) -> ImportNeighbour | None:
        if identifier is None:
            return None
        return ImportNeighbour(
            original=original.get(identifier),
            remaining=remaining.get(identifier),
            removed=identifier in removed,
        )

    for identifier in sorted(removed):
        deleted_position = positions.get(identifier)
        if deleted_position is None or identifier not in original:
            continue
        records[identifier] = ActRecord(
            scene_id=identifier,
            act="delete",
            before=deleted_position,
            after=None,
            marks=[
                MarkChange(
                    scene_id=identifier, before=original[identifier], after=None
                ),
                *changes.get(identifier, ()),
            ],
            import_restore=ImportRestore(
                left=guard(deleted_position.left),
                right=guard(deleted_position.right),
                chapter_start=groups[identifier].first
                if original[identifier].start == "continue"
                else None,
            ),
        )
    kept = _positions([identifier for identifier in order if identifier not in removed])
    return [
        LayoutChange(
            form="novel",
            code="break_added",
            scene_id=identifier,
            scene_title=titles[identifier],
            previous_scene_id=left,
            previous_scene_title=titles.get(left) if left is not None else None,
        )
        for identifier in breaks
        for left in [kept[identifier].left]
    ]


def _restore_import_marks(
    scene_id: UUID,
    after: list[ReadingScene],
    order: list[UUID],
    marks: dict[UUID, LayoutMark],
    records: dict[UUID, ActRecord],
) -> list[UUID]:
    positions = _positions(order)
    pending = [scene_id]
    checked: dict[UUID, ActRecord] = {}
    while pending:
        identifier = pending.pop()
        if identifier in checked:
            continue
        record = records.get(identifier)
        if record is None or record.import_restore is None or record.before is None:
            return []
        if positions.get(identifier) != record.before or any(
            marks.get(change.scene_id) != change.after for change in record.marks
        ):
            return []
        checked[identifier] = record
        for neighbour, guard in (
            (record.before.left, record.import_restore.left),
            (record.before.right, record.import_restore.right),
        ):
            if neighbour is None or guard is None:
                continue
            current = marks.get(neighbour)
            if current == guard.original:
                continue
            if not guard.removed:
                if current != guard.remaining:
                    return []
            else:
                other = records.get(neighbour)
                if (
                    other is None
                    or other.import_restore is None
                    or not any(
                        change.scene_id == neighbour and change.before == guard.original
                        for change in other.marks
                    )
                ):
                    return []
                pending.append(neighbour)

    restored = marks.copy()
    for record in checked.values():
        for change in record.marks:
            _apply_mark(restored, change.scene_id, change.before)
    groups = chapters(after, restored, "novel")
    for identifier, record in checked.items():
        assert record.import_restore is not None
        group = groups.get(identifier)
        if group is None or (
            record.import_restore.chapter_start is not None
            and group.first != record.import_restore.chapter_start
        ):
            return []
    marks.clear()
    marks.update(restored)
    for identifier in checked:
        del records[identifier]
    return [identifier for identifier in order if identifier in checked]


def _affected_scenes(
    before: dict[UUID, Chapter],
    after: dict[UUID, Chapter],
    original: dict[UUID, LayoutMark],
    marks: dict[UUID, LayoutMark],
    titles: dict[UUID, str],
) -> list[UUID]:
    return [
        identifier
        for identifier, current in after.items()
        if (old := before.get(identifier)) is not None
        and (
            old != current
            or _volume_name(old.volume, original, titles)
            != _volume_name(current.volume, marks, titles)
        )
    ]


def leave_out_without_group_changes(
    form: OutputForm,
    order: list[ReadingScene],
    marks: dict[UUID, LayoutMark],
    records: dict[UUID, ActRecord],
    toggled: dict[UUID, bool],
) -> bool:
    # Keep the sequential rules when a toggle may restore or move a chapter,
    # transfer a volume, or break a continuation.
    if any(
        not left_out
        or (
            (record := records.get(identifier)) is not None
            and record.act == "bring_back"
        )
        for identifier, left_out in toggled.items()
    ):
        return False

    active = included(order, marks)
    groups = chapters(active, marks, form)
    origins: dict[UUID, Neighbours | None] = {}
    left = None
    for index, scene in enumerate(active):
        identifier = scene.id
        if identifier not in toggled:
            left = identifier
            continue
        right = active[index + 1].id if index + 1 < len(active) else None
        original = marks.get(identifier, LayoutMark(scene_id=identifier))
        following = marks.get(right) if right is not None else None
        group = groups[identifier]
        if (
            original.start in {"volume", "continue"}
            or (following is not None and following.start == "continue")
            or (
                group.first == identifier
                and right is not None
                and groups[right] == group
            )
        ):
            return False
        # Earlier toggles have run, while the scene on the right is still present.
        origins[identifier] = Neighbours(left=left, right=right)

    for identifier in toggled:
        origins.setdefault(identifier, None)
    for identifier, origin in origins.items():
        before = marks.get(identifier)
        after = (before or LayoutMark(scene_id=identifier)).model_copy(
            update={"left_out": True}
        )
        marks[identifier] = after
        records.pop(identifier, None)
        records[identifier] = ActRecord(
            scene_id=identifier,
            act="leave_out",
            before=origin,
            after=None,
            marks=[MarkChange(scene_id=identifier, before=before, after=after)],
        )
    return True


def revise_grouping(
    form: OutputForm,
    scene_id: UUID,
    before: list[ReadingScene],
    after: list[ReadingScene],
    marks: dict[UUID, LayoutMark],
    records: dict[UUID, ActRecord],
    *,
    act: LayoutAct,
) -> list[LayoutChange]:
    previous = marks.copy()
    old_order = [scene.id for scene in included(before, previous)]
    old_groups = chapters(before, previous, form)
    original = previous.get(scene_id, LayoutMark(scene_id=scene_id))
    if act in {"leave_out", "bring_back"}:
        marks[scene_id] = original.model_copy(update={"left_out": act == "leave_out"})
    new_order = [scene.id for scene in included(after, marks)]
    origin = _neighbours(old_order, scene_id)
    destination = _neighbours(new_order, scene_id)
    titles = {scene.id: scene.title for scene in [*before, *after]}
    candidate = records.get(scene_id)
    if (
        act == "restore"
        and candidate is not None
        and candidate.import_restore is not None
        and (
            restored_ids := _restore_import_marks(
                scene_id, after, new_order, marks, records
            )
        )
    ):
        groups = chapters(after, marks, form)
        affected = _affected_scenes(old_groups, groups, previous, marks, titles)
        return [
            LayoutChange(
                form=form,
                code="marks_restored",
                scene_id=identifier,
                scene_title=titles.get(identifier),
                other_scene_id=groups[identifier].first,
                other_scene_title=titles.get(groups[identifier].first),
                chapter=groups[identifier].name,
                volume=_volume_name(groups[identifier].volume, marks, titles),
                affected_scene_ids=affected if identifier == scene_id else [],
            )
            for identifier in restored_ids
        ]
    record = records.pop(scene_id, None)
    import_record = (
        record
        if act in {"restore", "delete"}
        and record is not None
        and record.import_restore is not None
        else None
    )
    saved_mark = record.original_import_mark() if record is not None else None
    if (
        record is not None
        and record.import_restore is not None
        and any(
            change.scene_id == scene_id and previous.get(scene_id) != change.after
            for change in record.marks
        )
    ):
        saved_mark = None
    untouched = import_record is not None and all(
        previous.get(change.scene_id) == change.after for change in import_record.marks
    )
    notices: list[LayoutChange] = []

    def announce(
        code: LayoutChangeCode,
        leader: UUID | None = None,
        chapter: str | None = None,
        volume: str | None = None,
        *,
        subject: UUID = scene_id,
        previous_scene: UUID | None = None,
    ) -> None:
        notices.append(
            LayoutChange(
                form=form,
                code=code,
                scene_id=subject,
                other_scene_id=leader,
                previous_scene_id=previous_scene,
                scene_title=titles.get(subject),
                other_scene_title=titles.get(leader) if leader else None,
                previous_scene_title=titles.get(previous_scene)
                if previous_scene
                else None,
                chapter=chapter,
                volume=volume,
            )
        )

    def keep_offer(mark: LayoutMark) -> None:
        records[scene_id] = ActRecord(
            scene_id=scene_id,
            act="restore",
            before=None,
            after=None,
            marks=[],
            import_offer=mark,
        )

    if (
        record is not None
        and record.import_restore is None
        and (act != "delete" or saved_mark is None)
        and REVERSE_ACT[record.act] == act
        and record.after == origin
        and record.before == destination
        and all(
            previous.get(change.scene_id) == change.after for change in record.marks
        )
    ):
        for change in record.marks:
            _apply_mark(marks, change.scene_id, change.before)
        groups = chapters(after, marks, form)
        restored = groups.get(scene_id)
        restored_notices = [
            LayoutChange(
                form=form,
                code="marks_restored",
                scene_id=scene_id,
                other_scene_id=restored.first if restored else None,
                scene_title=titles.get(scene_id),
                other_scene_title=titles.get(restored.first) if restored else None,
                chapter=restored.name if restored else None,
                volume=_volume_name(restored.volume, marks, titles)
                if restored
                else None,
                affected_scene_ids=_affected_scenes(
                    old_groups, groups, previous, marks, titles
                ),
            )
        ]
        if act == "restore" and saved_mark is not None and restored is not None:
            notices.extend(restored_notices)
            if saved_mark.start == "continue" and marks.get(scene_id) != saved_mark:
                announce(
                    "break_added",
                    restored.first,
                    restored.name,
                    previous_scene=destination.left if destination else None,
                )
            if marks.get(scene_id) != saved_mark:
                notices.append(
                    import_offer_notice(saved_mark, titles[scene_id], restored.first)
                )
                keep_offer(saved_mark)
            return notices
        return restored_notices

    if old_order == new_order:
        if previous.get(scene_id) != marks.get(scene_id):
            records[scene_id] = ActRecord(
                scene_id=scene_id,
                act=act,
                before=origin,
                after=destination,
                marks=[
                    MarkChange(
                        scene_id=scene_id,
                        before=previous.get(scene_id),
                        after=marks.get(scene_id),
                    )
                ],
            )
        return []

    old = old_groups.get(scene_id)
    left = destination.left if destination else None
    right = destination.right if destination else None
    preceding = old_groups.get(left) if left is not None else None
    succeeding = old_groups.get(right) if right is not None else None
    inside = preceding is not None and preceding == succeeding
    departing = origin is not None
    old_volume = old.volume if old else None
    chapter_holder: UUID | None = None
    volume_holder: UUID | None = None

    if (
        old is not None
        and old.first == scene_id
        and (form == "novel" or original.start in {"chapter", "volume"})
    ):
        follower = next(
            (
                identifier
                for identifier, chapter in old_groups.items()
                if identifier != scene_id and chapter == old
            ),
            None,
        )
        if follower is not None:
            inherited = original.model_dump(exclude={"scene_id", "left_out"})
            inherited["start"] = "volume" if old_volume == scene_id else "chapter"
            if original.heading is None and original.title is None:
                inherited["title"] = old.name
            if old_volume == scene_id and not (
                original.volume_heading or original.volume_title
            ):
                inherited["volume_title"] = titles[scene_id]
            marks[follower] = LayoutMark(scene_id=follower, **inherited)
            chapter_holder = follower
            if old_volume == scene_id:
                volume_holder = follower
            announce(
                "chapter_transferred",
                follower,
                old.name,
                _volume_name(old_volume, previous, titles),
            )
        elif old_volume == scene_id:
            next_chapter = next(
                (
                    chapter
                    for chapter in old_groups.values()
                    if chapter.volume == scene_id and chapter.first != scene_id
                ),
                None,
            )
            if next_chapter is not None:
                volume_holder = next_chapter.first
                mark = marks.get(volume_holder, LayoutMark(scene_id=volume_holder))
                marks[volume_holder] = mark.model_copy(
                    update={
                        "start": "volume",
                        "volume_heading": original.volume_heading,
                        "volume_title": original.volume_title
                        or (
                            titles[scene_id]
                            if original.volume_heading is None
                            else None
                        ),
                        "volume_numbered": original.volume_numbered,
                    }
                )
                announce(
                    "volume_transferred",
                    volume_holder,
                    next_chapter.name,
                    _volume_name(volume_holder, marks, titles),
                )
            elif destination is None:
                announce(
                    "volume_empty",
                    scene_id,
                    old.name,
                    _volume_name(scene_id, marks, titles),
                )

    mark = marks.get(scene_id, LayoutMark(scene_id=scene_id))
    if chapter_holder is not None:
        cleared = LayoutMark(scene_id=scene_id, left_out=mark.left_out)
        _apply_mark(marks, scene_id, cleared if cleared.left_out else None)
    elif volume_holder is not None:
        marks[scene_id] = mark.model_copy(
            update={
                "start": "chapter",
                "volume_heading": None,
                "volume_title": None,
                "volume_numbered": None,
            }
        )

    mark = marks.get(scene_id, LayoutMark(scene_id=scene_id))
    joined = departing and original.start in {"join", "continue"}
    broken_import = (
        act == "restore" and saved_mark is not None and saved_mark.start == "continue"
    )
    # An unmarked screenplay scene already joins the episode before it.
    default_join = inside and form == "screenplay" and mark.start is None
    if (
        destination is not None
        and (inside or joined or broken_import)
        and not default_join
    ):
        update: dict[str, object] = {"start": "join" if left is not None else "chapter"}
        if mark.start == "volume":
            announce(
                "volume_closed",
                scene_id,
                chapter=old.name if old else None,
                volume=_volume_name(scene_id, marks, titles),
            )
            update.update(volume_heading=None, volume_title=None, volume_numbered=None)
        marks[scene_id] = mark.model_copy(update=update)
    elif destination is not None and mark.start == "volume" and old_volume == scene_id:
        announce(
            "volume_moved",
            scene_id,
            old.name if old else None,
            _volume_name(scene_id, marks, titles),
        )
    elif destination is None and departing and original.start == "continue":
        marks[scene_id] = mark.model_copy(update={"start": "join"})

    old_previous = dict(zip(old_order, [None, *old_order], strict=False))
    new_previous = dict(zip(new_order, [None, *new_order], strict=False))
    broken: list[UUID] = []
    for identifier in new_order:
        continuing = marks.get(identifier)
        previous_mark = previous.get(identifier)
        if (
            identifier not in old_previous
            or previous_mark is None
            or previous_mark.start != "continue"
            or old_previous[identifier] == new_previous[identifier]
            or continuing is None
            or (continuing.start not in {"continue", "join"} and identifier != scene_id)
        ):
            continue
        if continuing.start == "continue":
            marks[identifier] = continuing.model_copy(update={"start": "join"})
        broken.append(identifier)

    groups = chapters(after, marks, form)
    current = groups.get(scene_id)
    if current is not None:
        if inside and (old is None or old.first != current.first):
            announce(
                "scene_joined",
                current.first,
                current.name,
                _volume_name(current.volume, marks, titles),
            )
        elif joined and old is not None and old.first != current.first:
            announce(
                "chapter_changed",
                current.first,
                current.name,
                _volume_name(current.volume, marks, titles),
            )
        elif old is not None and old.first == scene_id and current.volume != old_volume:
            announce(
                "volume_changed",
                left,
                current.name,
                _volume_name(current.volume, marks, titles),
            )
    for identifier in broken:
        group = groups[identifier]
        announce(
            "break_added",
            identifier,
            group.name,
            _volume_name(group.volume, marks, titles),
            previous_scene=new_previous[identifier],
        )
    if broken_import and current is not None:
        announce("break_added", current.first, current.name, previous_scene=left)

    if act == "restore" and saved_mark is not None and current is not None:
        if marks.get(scene_id) != saved_mark:
            notices.append(
                import_offer_notice(saved_mark, titles[scene_id], current.first)
            )
    elif record is not None and current is not None:
        holder = next(
            (
                groups[change.scene_id]
                for change in record.marks
                if change.scene_id != scene_id
                and change.scene_id in groups
                and change.after is not None
                and change.after.start in {"chapter", "volume"}
                and (change.before is None or change.before.start != change.after.start)
            ),
            None,
        )
        if holder is None and (origin is None or destination == record.before):
            holder = groups.get(right) if right is not None else current
        if holder is not None:
            announce(
                "start_retained",
                holder.first,
                holder.name,
                _volume_name(holder.volume, marks, titles),
            )

    affected = _affected_scenes(old_groups, groups, previous, marks, titles)
    reported: set[tuple[LayoutChangeCode, UUID]] = set()
    for identifier in affected:
        if identifier == scene_id:
            continue
        previous_group, group = old_groups[identifier], groups[identifier]
        old_first = scene_id if group.first == chapter_holder else group.first
        old_volume_id = (
            scene_id
            if volume_holder is not None and group.volume == volume_holder
            else group.volume
        )
        if (old_first, group.name) != (previous_group.first, previous_group.name):
            key: tuple[LayoutChangeCode, UUID] = ("chapter_changed", group.first)
        elif (old_volume_id, _volume_name(group.volume, marks, titles)) != (
            previous_group.volume,
            _volume_name(previous_group.volume, previous, titles),
        ):
            key = ("volume_changed", group.first)
        else:
            continue
        if key not in reported:
            reported.add(key)
            announce(
                key[0],
                group.first if key[0] == "chapter_changed" else group.volume,
                group.name,
                _volume_name(group.volume, marks, titles),
                subject=group.first,
            )

    changes = [
        MarkChange(
            scene_id=identifier,
            before=previous.get(identifier),
            after=marks.get(identifier),
        )
        for identifier in sorted(previous.keys() | marks.keys())
        if previous.get(identifier) != marks.get(identifier)
    ]
    if (
        untouched
        and import_record is not None
        and (current_mark := marks.get(scene_id)) != saved_mark
        and import_record.before is not None
        and import_record.import_restore is not None
        and all(
            neighbour is None
            or guard is None
            or guard.removed
            or previous.get(neighbour) in (guard.original, guard.remaining)
            for neighbour, guard in (
                (import_record.before.left, import_record.import_restore.left),
                (import_record.before.right, import_record.import_restore.right),
            )
        )
    ):
        # Keep the original snapshot while the other imported pieces are absent.
        # The scene's provisional mark is now the value a later restore must see.
        records[scene_id] = import_record.model_copy(
            update={
                "marks": [
                    change.model_copy(update={"after": current_mark})
                    if change.scene_id == scene_id
                    else change
                    for change in import_record.marks
                ]
            }
        )
    elif act == "restore" and saved_mark is not None:
        if marks.get(scene_id) != saved_mark:
            keep_offer(saved_mark)
    elif (
        changes
        or saved_mark is not None
        or any(identifier != scene_id for identifier in affected)
    ):
        records[scene_id] = ActRecord(
            scene_id=scene_id,
            act=act,
            before=origin,
            after=destination,
            marks=changes,
            import_offer=saved_mark if marks.get(scene_id) != saved_mark else None,
        )
    return notices
