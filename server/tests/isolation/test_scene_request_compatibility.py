from uuid import uuid4

from app.services.entities import EntityStore
from app.services.entity_data import EntityContent
from app.services.outline import OutlineStore
from app.services.outline_data import OutlineCreate
from app.services.scene_context import (
    PreparedScene,
    load_scene_prompts,
    prepare_context,
)
from app.services.scene_context_data import ContextRequest
from app.services.scene_data import (
    DraftText,
    SceneBrief,
    ScenePlan,
    StyleSample,
    Writing,
    hash_text,
)
from app.services.scene_generation import SceneGeneration
from app.services.scene_versions import SceneVersions
from app.services.scenes import SceneStore
from app.services.screenplay_runs import prepare_screenplay_calls
from tests.isolation.test_assist import configured as configured
from tests.isolation.test_scenes import writer


async def test_builtin_scene_requests_match_task_099_baseline(app, configured):
    async with writer(app, configured) as (session, project):
        store = SceneStore(session, project)
        versions = SceneVersions(store)
        await store.save_writing(
            Writing(
                style_notes="Keep the sentences short.",
                style_samples=[StyleSample(label="A sample", text="The bell rang.")],
            )
        )
        card = await EntityStore.from_project(session, project, locked=True).create(
            EntityContent(
                kind="character",
                name="Pip",
                data={
                    "true_self": {
                        "motive": "m" * 1900,
                        "hides": "h" * 1900,
                        "identity": "i" * 1900,
                    }
                },
            )
        )
        node = await OutlineStore(session, project, locked=True).create(
            OutlineCreate(title="The bridge", purpose="A crossing")
        )
        for title, text in (
            ("Before", "a" * 8500 + "\nLast paragraph."),
            ("Crossing", "Pip opened the gate."),
            ("After", "A cart turned."),
        ):
            row = await store.create(
                ScenePlan(
                    title=title,
                    brief=SceneBrief(
                        reveals=f"A line from {title}",
                        pov_id=card.id,
                        notes="Bring a lantern.",
                    ),
                    outline_node_ids=[node.id] if title == "Crossing" else [],
                ),
                place=True,
            )
            await versions.save_draft(row.id, 0, DraftText(text=text))
            await versions.choose_draft(row.id, 1)
            if title == "Crossing":
                scene_id = row.id
        await SceneVersions(store, "screenplay").save_draft(
            scene_id, 0, DraftText(text="EXT. BRIDGE - DAY\nPip opens the gate.")
        )
        prompts = load_scene_prompts()
        requests = {
            "approaches": ContextRequest(
                tool="scene_approaches", author_note="At dusk"
            ),
            "write": ContextRequest(tool="scene_write", direction="Begin at the gate."),
            "revise": ContextRequest(
                tool="scene_revise", draft_revision=1, instruction="Make it quieter."
            ),
            "continue": ContextRequest(tool="scene_continue", draft_revision=1),
            "screenplay_revise": ContextRequest(
                tool="scene_revise",
                format="screenplay",
                draft_revision=1,
                instruction="Make it quieter.",
            ),
        }

        def digest(tool, prepared, cap=None):
            generation = SceneGeneration(
                None,
                project.owner_id,
                project.id,
                uuid4(),
                scene_id,
                uuid4(),
                tool,
                prepared,
                "",
                "",
                "",
                output_cap_tokens=cap,
            )
            return hash_text(generation.request(0).model_dump_json())

        actual = {}
        for name, request in requests.items():
            _, contexts = await prepare_context(store, scene_id, request, prompts)
            for size, prepared in contexts.items():
                actual[f"{name}/{size}"] = digest(
                    request.tool,
                    prepared,
                    cap=4096 if request.tool == "scene_revise" else None,
                )
        (adaptations, _omitted) = await prepare_screenplay_calls(
            store, [scene_id], (prompts["_screenwriter"], prompts["screenplay_adapt"])
        )
        (adapted,) = adaptations
        actual["screenplay_adapt"] = digest(
            "screenplay_adapt",
            PreparedScene((), (adapted.call,), adapted.preview, adapted.call.trace),
            cap=4096,
        )

    # SHA-256 of the UTF-8 TextRequest JSON emitted at 400fdc4f, before task 099.
    assert actual == {
        "approaches/standard": (
            "1a577d02ee1b76a0472ff93e5da6ccdef5476ff54319ab2c911c1dc071cf8dd0"
        ),
        "approaches/wide": (
            "b92373a9f57d2a76cf522219dfcb3b0819643e4dc1fa7737170f4c718d018cf2"
        ),
        "write/standard": (
            "aee6ed9e2c4c88ee9a3aa59aea3560de72d29ccd85b3462b0d7834565ec9e93d"
        ),
        "write/wide": (
            "b0330006d13799e0d0b97eb89825f7d1b69ef534913014816456a3b209f209b4"
        ),
        "revise/standard": (
            "680703503f36563dcf1448524412f9b64b0e6d2f945a6749f116304c34627529"
        ),
        "revise/wide": (
            "157c00380a1faf31b4bd4ea9f01f49f54d5a2ab2996b47eb6626b4261ea7286e"
        ),
        "continue/standard": (
            "9e64bba093c233ddb977dfbc840cbb1e9b420e3c0137b7d6f555c76c9efde2ef"
        ),
        "continue/wide": (
            "90898bb9da1f721a423affc827433b9042619058486f2daf79f8eff4a13ccd0f"
        ),
        "screenplay_revise/standard": (
            "4b59aae8f97b180acffa0e172a2d474ca0c7383417b1b2822686c093912bbf6c"
        ),
        "screenplay_revise/wide": (
            "4b59aae8f97b180acffa0e172a2d474ca0c7383417b1b2822686c093912bbf6c"
        ),
        "screenplay_adapt": (
            "9420972268dbf468daf38fa7c85b4928e74469a53042bc8c4d54774ba9fdd3c2"
        ),
    }
