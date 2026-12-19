import ast
import inspect

from app.core.config import SERVER_DIR
from app.services.scene_versions import SceneVersions


def test_scene_version_writes_are_limited_to_the_store():
    # Audit new access sites even when the new code aliases the model or uses
    # the generic repository. An additional reader must add itself here.
    accesses = set()
    for source in (SERVER_DIR / "app").rglob("*.py"):
        tree = ast.parse(source.read_text(encoding="utf-8"))
        if any(
            isinstance(node, ast.Name)
            and node.id in {"SceneVersion", "SceneVersions"}
            or isinstance(node, ast.Attribute)
            and node.attr in {"SceneVersion", "SceneVersions", "_versions"}
            or isinstance(node, ast.alias)
            and node.name in {"SceneVersion", "SceneVersions", "*"}
            or isinstance(node, ast.Constant)
            and node.value == "scene_versions"
            for node in ast.walk(tree)
        ):
            accesses.add(source.relative_to(SERVER_DIR / "app").as_posix())
    assert accesses == {
        "api/bundles.py",
        "api/scenes.py",
        "db/models/__init__.py",
        "db/models/scenes.py",
        "db/migrations/versions/0015_scene_workbench_tables.py",
        "db/migrations/versions/0016_output_tables.py",
        "db/migrations/versions/0018_scene_version_numbers.py",
        "db/migrations/versions/0023_link_import_versions.py",
        "services/bundle_scenes.py",
        "services/manuscript_import/store.py",
        "services/scene_adaptations.py",
        "services/review/context.py",
        "services/review/references.py",
        "services/scene_assembly.py",
        "services/scene_context.py",
        "services/scene_generation.py",
        "services/scene_versions.py",
        "services/screenplay_outcomes.py",
        "services/screenplay_runs.py",
    }
    for reader in (
        "api/bundles.py",
        "api/scenes.py",
        "services/bundle_scenes.py",
        "services/review/context.py",
        "services/review/references.py",
        "services/scene_assembly.py",
        "services/scene_context.py",
        "services/scene_generation.py",
        "services/screenplay_outcomes.py",
        "services/screenplay_runs.py",
    ):
        tree = ast.parse((SERVER_DIR / "app" / reader).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                assert node.func.attr not in {"update", "delete_rows", "soft_delete"}
            if isinstance(node, ast.Attribute) and isinstance(
                node.ctx, (ast.Store, ast.Del)
            ):
                assert node.attr not in {
                    "content",
                    "origin",
                    "parent_ids",
                    "manifest",
                    "text_hash",
                    "version_number",
                }

    tree = ast.parse(inspect.getsource(SceneVersions))
    [store] = tree.body
    assert isinstance(store, ast.ClassDef)
    mutations = {}
    for method in store.body:
        if not isinstance(method, ast.AsyncFunctionDef):
            continue
        for node in ast.walk(method):
            if not isinstance(node, ast.Call) or not isinstance(
                node.func, ast.Attribute
            ):
                continue
            target = node.func.value
            if not (
                isinstance(target, ast.Call)
                and isinstance(target.func, ast.Attribute)
                and target.func.attr == "_versions"
                and node.func.attr != "list"
                and node.func.attr != "get"
            ):
                continue
            mutations[method.name, node.func.attr] = {
                field.arg for field in node.keywords
            }
    assert mutations == {
        ("set_note", "update"): {"note"},
        ("_record_choice", "update"): {"ever_chosen"},
        ("_wipe", "update"): {
            "content",
            "manifest",
            "note",
            "title",
            "text_hash",
            "erased_at",
        },
        ("_insert_version", "create"): {
            "scene_id",
            "format",
            "version_number",
            "source_version_id",
            "import_id",
            "origin",
            "saved_as",
            "parent_ids",
            "flavour",
            "title",
            "content",
            "char_count",
            "text_hash",
            "stop",
            "note",
            "run_id",
            "action_id",
            "call_id",
            "manifest",
            "ever_chosen",
            None,
        },
    }
