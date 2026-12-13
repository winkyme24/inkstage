from uuid import UUID, uuid4

import pytest

from app.core.errors import AppError
from app.services.output_data import LayoutMark, LayoutSettings, ReadingScene
from app.services.output_grouping import chapters, revise_grouping
from app.services.output_layouts import OutputLayouts
from app.services.scene_data import ScenePlan
from app.services.scenes import SceneStore
from tests.isolation.test_assist import configured as configured
from tests.isolation.test_scenes import writer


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
        assert "chapter_restored" in codes(restored)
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
    assert "volume_restored" in codes(changes)
    grouped = chapters(before, marks, "novel")
    assert grouped[four.id].volume == grouped[five.id].volume == opener.id


def test_only_chapter_keeps_volume_and_restores_unless_holder_changed():
    one, two, three = before = reading(3)
    marks = by_id(mark(two, "volume", volume_title="Only volume"))
    history = {}
    after = [two, one, three]
    # Explicitly start the volume that follows, so two is a one-chapter volume.
    marks[three.id] = mark(three, "volume", volume_title="Following volume")
    changes = revise_grouping("novel", two.id, before, after, marks, history)
    assert codes(changes) == ["volume_empty", "volume_changed"]
    assert marks[two.id].volume_title == "Only volume"
    assert codes(revise_grouping("novel", two.id, after, before, marks, history)) == [
        "volume_restored",
        "volume_changed",
    ]

    marks = by_id(mark(two, "volume", volume_title="Saved volume"))
    after = [one, three]
    revise_grouping("novel", two.id, before, after, marks, history)
    marks[three.id] = mark(three, "volume", volume_title="Changed volume")
    assert codes(revise_grouping("novel", two.id, after, before, marks, history)) == [
        "volume_changed"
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
    ) == ["volume_restored"]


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
    assert codes(changes) == ["chapter_restored", "volume_restored"]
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
                LayoutSettings(),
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
                LayoutSettings(),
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
        "chapter_restored"
    }
    async with writer(app, configured) as (session, project):
        layout = await OutputLayouts(session, project).get("novel")
        assert layout.revision == 3
        assert {value.scene_id: value.start for value in layout.marks} == {
            first_id: "chapter",
            UUID(second_id): "join",
        }
