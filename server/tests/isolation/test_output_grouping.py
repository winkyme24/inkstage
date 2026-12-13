from random import Random
from uuid import UUID, uuid4

import pytest

from app.core.errors import AppError
from app.services.output_data import (
    LayoutMark,
    NovelLayoutSettings,
    ReadingScene,
    ScreenplayLayoutSettings,
)
from app.services.output_grouping import chapters
from app.services.output_grouping import revise_grouping as apply_grouping
from app.services.output_layouts import OutputLayouts
from app.services.scene_data import ScenePlan
from app.services.scenes import SceneStore
from tests.isolation.test_assist import configured as configured
from tests.isolation.test_scenes import writer


def revise_grouping(form, scene_id, before, after, marks, records, *, left_out=None):
    if left_out is not None:
        act = "leave_out" if left_out else "bring_back"
    elif not any(scene.id == scene_id for scene in after):
        act = "delete"
    elif not any(scene.id == scene_id for scene in before):
        act = "restore" if scene_id in records else "create"
    else:
        act = "move"
    return apply_grouping(form, scene_id, before, after, marks, records, act=act)


def reading(count=5):
    return [ReadingScene(uuid4(), f"Scene {number}") for number in range(count)]


def mark(scene, start, **details):
    return LayoutMark(scene_id=scene.id, start=start, **details)


def by_id(*marks):
    return {mark.scene_id: mark for mark in marks}


def codes(changes):
    return [change.code for change in changes]


def test_form_defaults_and_explicit_grouping():
    first, second, third, fourth, fifth = order = reading()
    assert [group.first for group in chapters(order, {}, "novel").values()] == [
        scene.id for scene in order
    ]
    assert {group.first for group in chapters(order, {}, "screenplay").values()} == {
        first.id
    }
    marks = by_id(
        mark(
            first, "volume", heading="Chapter heading", volume_heading="Volume heading"
        ),
        mark(second, "join"),
        mark(third, "continue"),
        mark(fourth, None, left_out=True),
        mark(fifth, "chapter"),
    )
    grouped = chapters(order, marks, "novel")
    assert grouped[first.id] == grouped[second.id] == grouped[third.id]
    assert grouped[first.id].name == "Chapter heading"
    assert grouped[fifth.id].volume == first.id
    assert fourth.id not in grouped


@pytest.mark.parametrize("index", [1, 2, 3])
@pytest.mark.parametrize("operation", ["delete", "move"])
def test_first_middle_and_last_joined_scene_removed_and_restored(index, operation):
    previous, first, middle, last, next_scene = before = reading()
    group = [first, middle, last]
    subject = before[index]
    marks = by_id(
        mark(first, "chapter", heading="Original heading"),
        mark(middle, "join"),
        mark(last, "join"),
    )
    history = {}
    after = [scene for scene in before if scene != subject]
    if operation == "move":
        after.append(subject)
    changed = revise_grouping("novel", subject.id, before, after, marks, history)
    surviving = [scene.id for scene in group if scene != subject]
    remaining = chapters(after, marks, "novel")
    assert {remaining[scene].first for scene in surviving} == {surviving[0]}
    assert {remaining[scene].name for scene in surviving} == {"Original heading"}
    if index == 1:
        assert changed[0].code == "chapter_transferred"
        assert changed[0].other_scene_id == middle.id
    elif operation == "move":
        assert changed[0].code == "chapter_changed"
        assert remaining[subject.id].first == next_scene.id
    else:
        assert not changed
    restored = revise_grouping("novel", subject.id, after, before, marks, history)
    if index == 1:
        assert "marks_restored" in codes(restored)
    assert {chapters(before, marks, "novel")[scene.id].first for scene in group} == {
        first.id
    }
    assert chapters(before, marks, "novel")[previous.id].first == previous.id


@pytest.mark.parametrize("operation", ["delete", "move_inside", "move_end", "left_out"])
def test_second_volume_keeps_its_chapters_when_opening_chapter_leaves(operation):
    one, two, opener, four, five = before = reading()
    marks = by_id(
        mark(one, "volume", volume_title="Volume one"),
        mark(opener, "volume", heading="Chapter three", volume_heading="Volume two"),
    )
    history = {}
    after = [one, two, four, five]
    if operation == "move_inside":
        after.insert(1, opener)
    if operation == "move_end":
        after.append(opener)
    if operation == "left_out":
        after = before
    changes = revise_grouping(
        "novel",
        opener.id,
        before,
        after,
        marks,
        history,
        left_out=True if operation == "left_out" else None,
    )
    assert "volume_transferred" in codes(changes)
    assert changes[0].other_scene_id == four.id and changes[0].volume == "Volume two"
    grouped = chapters(after, marks, "novel")
    assert grouped[four.id].volume == grouped[five.id].volume == four.id
    if operation.startswith("move"):
        assert grouped[opener.id].name == "Chapter three"
    if operation == "move_inside":
        assert "volume_changed" in codes(changes)
    changes = revise_grouping(
        "novel",
        opener.id,
        after,
        before,
        marks,
        history,
        left_out=False if operation == "left_out" else None,
    )
    assert "marks_restored" in codes(changes)
    grouped = chapters(before, marks, "novel")
    assert grouped[four.id].volume == grouped[five.id].volume == opener.id


def test_only_chapter_moves_its_volume_and_an_edited_holder_keeps_the_start():
    one, two, three = before = reading(3)
    marks = by_id(mark(two, "volume", volume_title="Only volume"))
    history = {}
    after = [two, one, three]
    # Explicitly start the volume that follows, so two is a one-chapter volume.
    marks[three.id] = mark(three, "volume", volume_title="Following volume")
    changes = revise_grouping("novel", two.id, before, after, marks, history)
    assert codes(changes) == ["volume_moved", "volume_changed"]
    assert marks[two.id].volume_title == "Only volume"
    assert codes(revise_grouping("novel", two.id, after, before, marks, history)) == [
        "marks_restored",
    ]

    marks = by_id(mark(two, "volume", volume_title="Saved volume"))
    after = [one, three]
    revise_grouping("novel", two.id, before, after, marks, history)
    marks[three.id] = mark(three, "volume", volume_title="Changed volume")
    assert codes(revise_grouping("novel", two.id, after, before, marks, history)) == [
        "start_retained"
    ]
    assert marks[three.id].volume_title == "Changed volume"
    assert chapters(before, marks, "novel")[two.id].volume is None


@pytest.mark.parametrize("left_out", [False, True])
def test_only_chapter_can_leave_an_empty_volume(left_out):
    first, second, third = original = reading(3)
    marks = by_id(
        mark(second, "volume", volume_title="Empty volume"), mark(third, "volume")
    )
    history = {}
    after = original if left_out else [first, third]
    changes = revise_grouping(
        "novel",
        second.id,
        original,
        after,
        marks,
        history,
        left_out=True if left_out else None,
    )
    assert codes(changes) == ["volume_empty"]
    assert changes[0].volume == "Empty volume"
    assert marks[second.id].volume_title == "Empty volume"
    assert codes(
        revise_grouping(
            "novel",
            second.id,
            after,
            original,
            marks,
            history,
            left_out=False if left_out else None,
        )
    ) == (["marks_restored"] if left_out else [])


def test_front_boundary_and_inserting_between_continued_pieces():
    one, two, three, four, five = order = reading()
    marks = by_id(mark(two, "continue"), mark(three, "chapter"), mark(five, "join"))
    history = {}
    after = [one, five, two, three, four]
    changes = revise_grouping("novel", five.id, order, after, marks, history)
    assert codes(changes) == ["scene_joined", "break_added"]
    assert marks[two.id].start == "join"
    between = [one, five, two, three, four]
    moved = [one, two, five, three, four]
    assert chapters(moved, marks, "novel")[five.id].first == one.id
    revise_grouping("novel", five.id, after, between, marks, history)
    front = [five, one, two, three, four]
    assert codes(revise_grouping("novel", five.id, between, front, marks, history)) == [
        "chapter_changed"
    ]
    assert marks[five.id].start == "chapter"


def test_move_whole_chapter_within_volume_is_silent():
    one, two, three = before = reading(3)
    marks = by_id(mark(one, "volume"), mark(three, "chapter", heading="Own heading"))
    old_marks = marks.copy()
    after = [one, three, two]
    assert not revise_grouping("novel", three.id, before, after, marks, {})
    assert marks == old_marks


def test_joined_scene_moved_to_boundary_uses_the_earlier_chapter():
    one, two, three, four = before = reading(4)
    marks = by_id(mark(three, "chapter"), mark(four, "join"))
    after = [one, two, four, three]
    changes = revise_grouping("novel", four.id, before, after, marks, {})
    assert codes(changes) == ["chapter_changed"]
    assert changes[0].other_scene_id == two.id
    assert chapters(after, marks, "novel")[four.id].first == two.id


def test_chapter_moved_before_first_volume_has_no_volume():
    one, two, three = before = reading(3)
    marks = by_id(mark(one, "volume", volume_title="First volume"))
    after = [two, one, three]
    changes = revise_grouping("novel", two.id, before, after, marks, {})
    assert codes(changes) == ["volume_changed"]
    assert changes[0].volume is None
    grouped = chapters(after, marks, "novel")
    assert grouped[two.id].volume is None
    assert grouped[three.id].volume == one.id


def test_moved_continuation_becomes_an_ordinary_join():
    one, two, three, four = before = reading(4)
    marks = by_id(mark(two, "continue"), mark(three, "join"), mark(four, "chapter"))
    after = [one, three, four, two]
    changes = revise_grouping("novel", two.id, before, after, marks, {})
    assert codes(changes) == ["chapter_changed", "break_added"]
    assert marks[two.id].start == "join"
    assert changes[1].other_scene_id == two.id


def test_opening_scene_hands_both_starts_to_its_chapter():
    previous, opener, follower, next_chapter = before = reading(4)
    marks = by_id(
        mark(opener, "volume", heading="Own chapter", volume_heading="Own volume"),
        mark(follower, "join"),
        mark(next_chapter, "chapter"),
    )
    history = {}
    after = [previous, follower, next_chapter]
    changes = revise_grouping("novel", opener.id, before, after, marks, history)
    assert codes(changes) == ["chapter_transferred"]
    assert marks[follower.id].start == "volume"
    assert marks[follower.id].heading == "Own chapter"
    assert marks[follower.id].volume_heading == "Own volume"
    changes = revise_grouping("novel", opener.id, after, before, marks, history)
    assert codes(changes) == ["marks_restored"]
    assert chapters(before, marks, "novel")[next_chapter.id].volume == opener.id


def test_new_scene_joins_between_members_of_a_chapter():
    first, second, inserted = reading(3)
    before = [first, second]
    marks = by_id(mark(first, "chapter", title="Named chapter"), mark(second, "join"))
    after = [first, inserted, second]
    changes = revise_grouping("novel", inserted.id, before, after, marks, {})
    assert codes(changes) == ["scene_joined"]
    assert changes[0].chapter == "Named chapter"
    assert chapters(after, marks, "novel")[inserted.id].first == first.id


def test_second_departure_replaces_or_retires_the_record():
    a, b, c = original = reading(3)
    marks = by_id(
        mark(a, "chapter", heading="1"),
        mark(b, "chapter", heading="2"),
        mark(c, "volume", heading="3", volume_heading="V"),
    )
    records = {}
    first = [a, c, b]
    second = [c, a, b]
    end = [a, b, c]
    revise_grouping("novel", c.id, original, first, marks, records)
    revise_grouping("novel", c.id, first, second, marks, records)
    assert records[c.id].before.left == a.id
    revise_grouping("novel", c.id, second, end, marks, records)
    assert c.id not in records
    assert [item.scene_id for item in marks.values() if item.start == "volume"] == [
        b.id
    ]
    assert chapters(end, marks, "novel")[c.id].volume == b.id


def test_delete_after_regrouping_uses_current_marks():
    a, b, c, d = original = reading(4)
    marks = by_id(
        mark(a, "chapter", heading="1"),
        mark(b, "chapter", heading="2"),
        mark(c, "join"),
        mark(d, "chapter", heading="4"),
    )
    records = {}
    moved = [a, c, d, b]
    revise_grouping("novel", b.id, original, moved, marks, records)
    marks[b.id] = mark(b, "chapter", heading="New heading")
    regrouped = [a, d, b, c]
    revise_grouping("novel", c.id, moved, regrouped, marks, records)
    removed = [a, d, c]
    revise_grouping("novel", b.id, regrouped, removed, marks, records)
    assert b.id not in records
    revise_grouping("novel", b.id, removed, regrouped, marks, records)
    assert chapters(regrouped, marks, "novel")[b.id].name == "New heading"
    assert chapters(regrouped, marks, "novel")[c.id].name == "2"


def test_delete_replaces_a_move_record_and_restore_gives_new_volume_back():
    a, b, c, d, e = original = reading()
    marks = by_id(
        mark(a, "volume", heading="1", volume_heading="V1"),
        mark(b, "volume", heading="2", volume_heading="V2"),
    )
    records = {}
    moved = [a, c, d, b, e]
    revise_grouping("novel", b.id, original, moved, marks, records)
    marks[b.id] = mark(b, "volume", heading="2", volume_heading="New volume")
    deleted = [a, c, d, e]
    revise_grouping("novel", b.id, moved, deleted, marks, records)
    assert marks[e.id].volume_heading == "New volume"
    assert marks[b.id].volume_heading is None
    assert records[b.id].before.left == d.id and records[b.id].before.right == e.id
    assert codes(revise_grouping("novel", b.id, deleted, moved, marks, records)) == [
        "marks_restored"
    ]
    assert marks[b.id].volume_heading == "New volume"
    assert e.id not in marks


@pytest.mark.parametrize(
    "edited", ["moved_heading", "holder_heading", "volume_heading"]
)
def test_authors_edits_block_a_reverse_without_losing_their_words(edited):
    a, b, c, d = original = reading(4)
    marks = by_id(
        mark(a, "volume", volume_heading="V1"),
        mark(b, "volume", heading="2", volume_heading="V2"),
        mark(c, "chapter", heading="3"),
        mark(d, "chapter", heading="4"),
    )
    records = {}
    moved = [a, c, d, b]
    revise_grouping("novel", b.id, original, moved, marks, records)
    edited_scene = b if edited == "moved_heading" else c
    field = "volume_heading" if edited == "volume_heading" else "heading"
    marks[edited_scene.id] = marks[edited_scene.id].model_copy(
        update={field: "Own words"}
    )
    changes = revise_grouping("novel", b.id, moved, original, marks, records)
    assert "marks_restored" not in codes(changes)
    [notice] = [change for change in changes if change.code == "start_retained"]
    assert notice.other_scene_id == c.id
    assert getattr(marks[edited_scene.id], field) == "Own words"
    assert marks[c.id].start == "volume"
    assert b.id not in records


def test_ordinary_return_joins_instead_of_splitting_someone_elses_chapter():
    a, b, c, d, e = original = reading()
    marks = by_id(
        mark(a, "chapter", heading="1"),
        mark(b, "join"),
        mark(c, "join"),
        mark(d, "volume", heading="4", volume_heading="V"),
    )
    records = {}
    revise_grouping("novel", d.id, original, original, marks, records, left_out=True)
    moved = [a, b, d, c, e]
    revise_grouping("novel", c.id, original, moved, marks, records)
    changes = revise_grouping(
        "novel", d.id, moved, moved, marks, records, left_out=False
    )
    assert "scene_joined" in codes(changes)
    assert "start_retained" in codes(changes)
    grouped = chapters(moved, marks, "novel")
    assert grouped[a.id] == grouped[b.id] == grouped[c.id] == grouped[d.id]
    assert marks[e.id].volume_heading == "V"


def test_return_checks_both_neighbours():
    a, b, c, d, inserted = reading()
    original = [a, b, c, d]
    marks = by_id(
        mark(a, "volume", volume_heading="V1"),
        mark(b, "volume", volume_heading="V2"),
    )
    records = {}
    moved = [a, c, d, b]
    revise_grouping("novel", b.id, original, moved, marks, records)
    with_insert = [a, inserted, c, d, b]
    revise_grouping("novel", inserted.id, moved, with_insert, marks, records)
    changes = revise_grouping(
        "novel", b.id, with_insert, [a, inserted, b, c, d], marks, records
    )
    assert "marks_restored" not in codes(changes)
    assert "start_retained" in codes(changes)
    assert marks[c.id].volume_heading == "V2"


def test_a_moved_one_chapter_volume_keeps_its_edited_heading():
    a, b = original = reading(2)
    marks = by_id(
        mark(a, "volume", volume_heading="First"),
        mark(b, "volume", volume_heading="Second"),
    )
    records = {}
    moved = [b, a]
    assert codes(revise_grouping("novel", b.id, original, moved, marks, records)) == [
        "volume_moved"
    ]
    marks[b.id] = marks[b.id].model_copy(update={"volume_heading": "Renamed"})
    revise_grouping("novel", b.id, moved, original, marks, records)
    assert marks[b.id].volume_heading == "Renamed"


@pytest.mark.parametrize("act", ["delete", "move", "leave_out", "insert"])
def test_exact_reverse_repairs_all_continuation_marks(act):
    a, b, c, d = original = reading(4)
    before = [a, b, c] if act == "insert" else original
    marks = by_id(mark(a, "chapter"), mark(b, "continue"), mark(c, "continue"))
    expected = marks.copy()
    records = {}
    scene = d if act == "insert" else b
    after = {
        "delete": [a, c, d],
        "move": [a, c, d, b],
        "leave_out": before,
        "insert": [a, b, d, c],
    }[act]
    revise_grouping(
        "novel",
        scene.id,
        before,
        after,
        marks,
        records,
        left_out=True if act == "leave_out" else None,
    )
    assert marks[c.id].start == "join"
    assert {item.scene_id for item in records[scene.id].marks} == {scene.id, c.id}
    restored = revise_grouping(
        "novel",
        scene.id,
        after,
        before,
        marks,
        records,
        left_out=False if act == "leave_out" else None,
    )
    assert codes(restored) == ["marks_restored"]
    assert marks == expected
    assert not records


@pytest.mark.parametrize("reverse_order", [False, True])
def test_overlapping_departures_are_only_undone_in_reverse_order(reverse_order):
    previous, a, b, c = original = reading(4)
    marks = by_id(
        mark(a, "chapter", heading="Original"), mark(b, "join"), mark(c, "join")
    )
    expected = marks.copy()
    records = {}
    no_a = [previous, b, c]
    neither = [previous, c]
    revise_grouping("novel", a.id, original, no_a, marks, records)
    revise_grouping("novel", b.id, no_a, neither, marks, records)
    if reverse_order:
        assert codes(revise_grouping("novel", b.id, neither, no_a, marks, records)) == [
            "marks_restored"
        ]
        assert codes(
            revise_grouping("novel", a.id, no_a, original, marks, records)
        ) == ["marks_restored"]
        assert marks == expected
    else:
        changes = revise_grouping(
            "novel", a.id, neither, [previous, a, c], marks, records
        )
        [notice] = [change for change in changes if change.code == "start_retained"]
        assert (notice.chapter, notice.other_scene_id) == ("Original", c.id)
        assert marks[c.id].heading == "Original"
        changes = revise_grouping(
            "novel", b.id, [previous, a, c], original, marks, records
        )
        assert "marks_restored" not in codes(changes)


def test_volume_closed_notice_keeps_its_words_and_only_exact_reverse_reopens_it():
    opener, follower, subject, next_volume = original = reading(4)
    marks = by_id(
        mark(opener, "chapter", heading="Arrival"),
        mark(follower, "join"),
        mark(subject, "volume", volume_heading="Own volume"),
        mark(next_volume, "volume", volume_heading="Next volume"),
    )
    expected = marks.copy()
    records = {}
    moved = [opener, subject, follower, next_volume]
    changes = revise_grouping("novel", subject.id, original, moved, marks, records)
    [closed] = [change for change in changes if change.code == "volume_closed"]
    assert closed.volume == "Own volume"
    assert marks[subject.id].start == "join"
    assert marks[subject.id].volume_heading is None
    assert codes(
        revise_grouping("novel", subject.id, moved, original, marks, records)
    ) == ["marks_restored"]
    assert marks == expected
    revise_grouping("novel", subject.id, original, moved, marks, records)
    moved_away = [opener, follower, next_volume, subject]
    revise_grouping("novel", subject.id, moved, moved_away, marks, records)
    assert marks[subject.id].start == "join" and records.get(subject.id) is None


def reading_groups(order, marks, form):
    """Read markers in order without using the writer's grouping helpers."""
    groups = {}
    chapter = None
    volume = None
    volume_heading = None
    for scene in order:
        spec = marks.get(scene.id)
        if spec and spec.left_out:
            continue
        boundary = spec.start if spec else None
        if boundary == "volume":
            volume = scene.id
            volume_heading = spec.volume_heading or spec.volume_title or scene.title
        if (
            chapter is None
            or boundary in ("chapter", "volume")
            or (boundary is None and form == "novel")
        ):
            chapter = scene.id
            heading = (spec.heading or spec.title if spec else None) or scene.title
        groups[scene.id] = (chapter, heading, volume, volume_heading)
    return groups


def assert_notices_cover_changes(scene, before, after, changes):
    for identifier in before.keys() & after.keys() - {scene.id}:
        old = before[identifier]
        new = after[identifier]
        if old == new:
            continue
        assert any(
            identifier in notice.affected_scene_ids
            or (
                (
                    new[0] in (notice.other_scene_id, notice.scene_id)
                    or (new[2] is not None and new[2] == notice.other_scene_id)
                )
                and (notice.chapter == new[1] or notice.volume == new[3])
            )
            for notice in changes
        ), (identifier, old, new, changes)


@pytest.mark.parametrize("form", ["novel", "screenplay"])
def test_random_sequences_announce_changes_and_exact_reverse_restores_marks(form):
    random = Random(6421)
    for number in range(35):
        order = reading(9)
        marks = by_id(
            *(
                mark(
                    scene,
                    start,
                    heading=f"Chapter {index}"
                    if start in {"volume", "chapter"}
                    else None,
                    volume_heading=f"Volume {index}" if start == "volume" else None,
                )
                for index, scene in enumerate(order)
                if (
                    start := random.choice(
                        ("chapter", "volume", "join", "continue", None)
                    )
                )
                is not None
            )
        )
        original = marks.copy()
        records = {}
        undo = []
        actors = order.copy()
        random.shuffle(actors)
        for index, subject in enumerate(actors[:5]):
            next_order = [scene for scene in order if scene != subject]
            mode = (
                "leave_out"
                if index == 0
                else random.choice(("move", "delete", "leave_out"))
            )
            if mode == "move":
                next_order.insert(random.randrange(len(next_order) + 1), subject)
            if mode == "leave_out":
                next_order = order
            prior, old_records = marks.copy(), records.copy()
            changes = revise_grouping(
                form,
                subject.id,
                order,
                next_order,
                marks,
                records,
                left_out=True if mode == "leave_out" else None,
            )
            assert_notices_cover_changes(
                subject,
                reading_groups(order, prior, form),
                reading_groups(next_order, marks, form),
                changes,
            )
            if subject.id not in records:
                # A layout act without mark or membership changes needs no record.
                marks, records = prior, old_records
                continue
            undo.append((subject, mode, order, prior))
            order = next_order

        assert undo, number
        for subject, mode, restored_order, expected in reversed(undo):
            old_groups = reading_groups(order, marks, form)
            changes = revise_grouping(
                form,
                subject.id,
                order,
                restored_order,
                marks,
                records,
                left_out=False if mode == "leave_out" else None,
            )
            assert codes(changes) == ["marks_restored"]
            assert marks == expected
            assert_notices_cover_changes(
                subject,
                old_groups,
                reading_groups(restored_order, marks, form),
                changes,
            )
            order = restored_order
        assert marks == original

        # Repeated acts on the same scene settle the previous record. Exercise
        # ordinary arrivals and departures without assuming they can be undone.
        for _ in range(20):
            subject = random.choice(order)
            if marks.get(subject.id) and marks[subject.id].left_out:
                act = "bring_back"
            else:
                act = random.choice(("move", "leave_out"))
            next_order = order.copy()
            if act == "move":
                next_order.remove(subject)
                next_order.insert(random.randrange(len(next_order) + 1), subject)
            old_groups = reading_groups(order, marks, form)
            changes = apply_grouping(
                form, subject.id, order, next_order, marks, records, act=act
            )
            assert_notices_cover_changes(
                subject, old_groups, reading_groups(next_order, marks, form), changes
            )
            order = next_order


def test_delete_and_exclusion_have_different_reverses():
    a, b, c, x = reading(4)
    marks = by_id(mark(a, "chapter"), mark(b, "join"), mark(c, "chapter"))
    records = {}
    book = [a, b, c]
    inserted = [a, x, b, c]
    apply_grouping("novel", x.id, book, inserted, marks, records, act="create")
    apply_grouping("novel", x.id, inserted, inserted, marks, records, act="leave_out")
    assert marks[x.id].left_out
    assert x.id not in chapters(inserted, marks, "novel")
    assert chapters(inserted, marks, "novel")[b.id].first == a.id

    marks = by_id(mark(a, "chapter"), mark(b, "chapter"), mark(c, "chapter"))
    records = {}
    apply_grouping("novel", b.id, book, book, marks, records, act="leave_out")
    inserted = [a, x, b, c]
    apply_grouping("novel", x.id, book, inserted, marks, records, act="create")
    apply_grouping("novel", b.id, inserted, inserted, marks, records, act="bring_back")
    assert records[b.id].act == "bring_back"
    deleted = [a, x, c]
    apply_grouping("novel", b.id, inserted, deleted, marks, records, act="delete")
    apply_grouping("novel", b.id, deleted, inserted, marks, records, act="restore")
    assert not marks[b.id].left_out
    assert b.id in chapters(inserted, marks, "novel")


@pytest.mark.parametrize(
    ("form", "start"), [("novel", "volume"), ("screenplay", "chapter")]
)
def test_move_and_reverse_restore_memberships_without_mark_changes(form, start):
    a, b, c = book = reading(3)
    marks = by_id(mark(c, start, heading="Opening"))
    original = marks.copy()
    records = {}
    moved = [c, a, b]
    apply_grouping(form, c.id, book, moved, marks, records, act="move")
    assert marks == original
    assert records[c.id].marks == []
    assert records[c.id].act == "move"
    changes = apply_grouping(form, c.id, moved, book, marks, records, act="move")
    assert codes(changes) == ["marks_restored"]
    assert set(changes[0].affected_scene_ids) >= {a.id, b.id}
    assert marks == original


@pytest.mark.parametrize("form", ["novel", "screenplay"])
def test_random_acts_and_their_immediate_reverse_restore_the_book(form):
    random = Random(8843)
    for _ in range(45):
        a, *book = reading(7)
        initial = by_id(
            *(
                mark(
                    scene,
                    random.choice(("chapter", "join", "continue", "volume", None)),
                )
                for scene in book
                if random.choice((False, True))
            )
        )
        subject = random.choice(book)
        removed = [scene for scene in book if scene != subject]
        for act, reverse in (
            ("create", "delete"),
            ("move", "move"),
            ("delete", "restore"),
            ("restore", "delete"),
            ("leave_out", "bring_back"),
            ("bring_back", "leave_out"),
        ):
            marks, records = initial.copy(), {}
            if act == "create":
                insert_at = random.randrange(len(book) + 1)
                actor, before, after = (
                    a,
                    book,
                    [*book[:insert_at], a, *book[insert_at:]],
                )
            elif act == "move":
                insert_at = random.randrange(len(book))
                actor, before = subject, book
                after = [*removed[:insert_at], actor, *removed[insert_at:]]
            elif act == "delete":
                actor, before, after = subject, book, removed
            elif act == "restore":
                actor, before, after = subject, removed, book
            else:
                actor, before, after = subject, book, book
                if act == "bring_back":
                    old = marks.get(actor.id, mark(actor, None))
                    marks[actor.id] = old.model_copy(update={"left_out": True})
            original = marks.copy()
            before_groups = reading_groups(before, original, form)
            notices = apply_grouping(
                form, actor.id, before, after, marks, records, act=act
            )
            after_groups = reading_groups(after, marks, form)
            assert_notices_cover_changes(actor, before_groups, after_groups, notices)
            recorded = actor.id in records
            notices = apply_grouping(
                form, actor.id, after, before, marks, records, act=reverse
            )
            back = reading_groups(before, marks, form)
            assert back == before_groups, (form, act, before, after)
            assert {
                key
                for key, item in marks.items()
                if item.start == "continue" and key in back
            } == {
                key
                for key, item in original.items()
                if item.start == "continue" and key in before_groups
            }, (form, act, actor.title, recorded)
            if recorded:
                assert marks == original
            assert_notices_cover_changes(actor, after_groups, back, notices)


async def test_layout_save_excludes_a_scene_that_just_joined(app, configured):
    async with writer(app, configured) as (session, project):
        store = SceneStore(session, project)
        layouts = OutputLayouts(session, project)
        first, second, third = [
            await store.create(ScenePlan(title=title), place=True)
            for title in ("First", "Second", "Third")
        ]
        settings = NovelLayoutSettings()
        await layouts.save(
            "novel",
            settings,
            [
                LayoutMark(scene_id=first.id, start="chapter"),
                LayoutMark(scene_id=second.id, start="join"),
                LayoutMark(scene_id=third.id, start="chapter"),
            ],
            0,
        )
        inserted = await store.create(
            ScenePlan(title="New scene"), place=True, before_id=second.id
        )
        layout = await layouts.get("novel")
        restored, notices = await layouts.save(
            "novel",
            settings,
            [
                item.model_copy(update={"left_out": True})
                if item.scene_id == inserted.id
                else item
                for item in layout.marks
            ],
            layout.revision,
        )
        assert not notices
        marks = by_id(*restored.marks)
        assert marks[inserted.id].left_out
        [record] = [
            item
            for item in (await layouts._rows())["novel"].act_records
            if item["scene_id"] == str(inserted.id)
        ]
        assert record["act"] == "leave_out"


async def test_scene_routes_return_notices_and_update_layout_revision(
    app, client, configured
):
    async with writer(app, configured) as (session, project):
        store = SceneStore(session, project)
        first = await store.create(ScenePlan(title="Opening"), place=True)
        second = await store.create(ScenePlan(title="Following"), place=True)
        layouts = OutputLayouts(session, project)
        for form in ("novel", "screenplay"):
            await layouts.save(
                form,
                NovelLayoutSettings()
                if form == "novel"
                else ScreenplayLayoutSettings(),
                [
                    LayoutMark(
                        scene_id=first.id, start="chapter", heading="Original heading"
                    ),
                    LayoutMark(scene_id=second.id, start="join"),
                ],
                0,
            )
        with pytest.raises(AppError, match="validation_failed"):
            await layouts.save(
                "novel",
                NovelLayoutSettings(),
                [LayoutMark(scene_id=uuid4())],
                1,
            )
        url = f"/api/projects/{project.id}/scenes/{first.id}"
        first_id, second_id = first.id, str(second.id)
    response = await client.delete(url, params={"revision": 1})
    assert response.status_code == 200
    changes = response.json()["layout_changes"]
    assert {item["form"] for item in changes} == {"novel", "screenplay"}
    assert {item["other_scene_id"] for item in changes} == {second_id}
    assert {item["chapter"] for item in changes} == {"Original heading"}
    async with writer(app, configured) as (session, project):
        assert (await OutputLayouts(session, project).get("novel")).revision == 2
    response = await client.post(url + "/restore", json={"revision": 2})
    assert response.status_code == 200
    assert {item["code"] for item in response.json()["layout_changes"]} == {
        "marks_restored"
    }
    async with writer(app, configured) as (session, project):
        layout = await OutputLayouts(session, project).get("novel")
        assert layout.revision == 3
        assert {value.scene_id: value.start for value in layout.marks} == {
            first_id: "chapter",
            UUID(second_id): "join",
        }
