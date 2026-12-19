import ast
import re

from app.core.config import SERVER_DIR

# These attributes describe model calls, application errors or owned records.
# The receiver alone can be ambiguous, so exempt only the observed module uses.
NON_ACCOUNT_READS = {
    "ai/errors.py": {"self.status"},
    "ai/metering.py": {
        "Action.status",
        "Credential.status",
        "action.status",
        "attempt.status",
        "ctx.role",
        "call.role",
        "call.status",
        "row.role",
    },
    "ai/own_keys.py": {"row.status"},
    "ai/providers/claude.py": {"item.role"},
    "ai/providers/compatible.py": {"item.role"},
    "ai/providers/openai_text.py": {"item.role"},
    "ai/router.py": {"action.status", "ctx.role", "pair.slot.status", "plan.role"},
    "ai/usage_totals.py": {"action_rows.c.status"},
    "api/assist.py": {"AssistRun.status", "run.status", "tool.role"},
    "api/credentials.py": {"row.status"},
    "api/reviews.py": {"run.status"},
    "api/usage.py": {"action.status", "call.status", "row.role", "row.status"},
    "core/errors.py": {"error.status"},
    "services/assist/adoption.py": {"run.status"},
    "services/assist/adoption_undo.py": {
        "entry.status",
        "preview.status",
        "self.status",
    },
    "services/assist/context.py": {"Idea.status"},
    "services/assist/runs.py": {"AssistRun.status", "run.status", "tool.role"},
    "services/bundle_import.py": {"idea.status"},
    "services/bundle_markdown.py": {"idea.status"},
    "services/credentials.py": {"Credential.status"},
    "services/ideas.py": {"Idea.status"},
    "services/manuscript_import/reader_process.py": {"error.status"},
    "services/manuscript_import/worker.py": {"result.status"},
    "services/review/runs.py": {
        "ReviewRun.status",
        "run.status",
        "receipt.status",
        "Action.status",
        "linked[0].status",
    },
    "services/scene_budget.py": {"AssistRun.status", "row.status"},
    "services/scene_estimate.py": {"ModelCall.status"},
    "services/scene_generation.py": {"run.status"},
    "services/scene_versions.py": {"run.status", "scene.status"},
    "services/screenplay_outcomes.py": {"run.status"},
}

ACCOUNT_FIELDS = {
    "role",
    "status",
    "email",
    "must_change_password",
    "password_hash",
    "display_name",
    "created_by_id",
}

FORBIDDEN_ROLE_TERMS = re.compile(
    r"super_admin|policy\.yaml|policy_file|actor_role|user_role|app\.core\.permissions",
    re.IGNORECASE,
)
OPERATOR_TERM = re.compile(r"\boperator\b", re.IGNORECASE)
ROLE_TERM = re.compile(r"\brole\b", re.IGNORECASE)

# Files under server/app where the word "role" is an AI call/message role or a
# character-card persona role, never an account role.
NON_ACCOUNT_ROLE_APP_FILES = {
    "ai/catalogue.py",
    "ai/estimate.py",
    "ai/metering.py",
    "ai/payer.py",
    "ai/providers/claude.py",
    "ai/providers/compatible.py",
    "ai/providers/openai_text.py",
    "ai/router.py",
    "ai/types.py",
    "api/assist.py",
    "api/playground.py",
    "api/usage.py",
    "db/models/metering.py",
    "locales/en.json",
    "locales/zh-CN.json",
    "services/assist/context.py",
    "services/assist/figures.py",
    "services/assist/runs.py",
    "services/assist/tools.py",
    "services/entity_data.py",
    "services/review/context.py",
    "services/review/limits.py",
    "services/review/runs.py",
    "services/scene_context.py",
    "services/scene_estimate.py",
    "services/scene_generation.py",
}

# Exact lines under server/app where "operator" refers to a SQL operator or the
# server operator who installs extensions.
ALLOWED_OPERATOR_APP_FILES = {
    "core/ownership.py",
    "extensions/__init__.py",
}

# Patterns in web/src where "role" is ARIA, AI message role, or character card role.
WEB_ALLOWED_ROLE_LINE = re.compile(
    r'role=|\[role=|"role":|MessageRole|persona\.role'
    r'|cards:role|"role"\s*,|/\*\s*Keep roles defined'
)


def _field_read(node: ast.AST) -> str | None:
    if (
        isinstance(node, ast.Attribute)
        and isinstance(node.ctx, ast.Load)
        and node.attr in ACCOUNT_FIELDS
    ):
        return ast.unparse(node)
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "getattr"
        and len(node.args) >= 2
        and isinstance(field := node.args[1], ast.Constant)
        and isinstance(field.value, str)
        and field.value in ACCOUNT_FIELDS
    ):
        return f"{ast.unparse(node.args[0])}.{field.value}"
    if (
        isinstance(node, ast.Subscript)
        and isinstance(node.ctx, ast.Load)
        and isinstance(node.slice, ast.Constant)
        and node.slice.value in ACCOUNT_FIELDS
        and (
            isinstance(node.value, ast.Attribute)
            and node.value.attr == "__dict__"
            or isinstance(node.value, ast.Call)
            and isinstance(node.value.func, ast.Name)
            and node.value.func.id == "vars"
        )
    ):
        return ast.unparse(node)
    return None


def _account_receivers(function: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    receivers = {
        arg.arg
        for arg in ast.walk(function.args)
        if isinstance(arg, ast.arg)
        and arg.annotation is not None
        and any(
            isinstance(part, ast.Name) and part.id in {"CurrentUser", "User"}
            for part in ast.walk(arg.annotation)
        )
    }
    assignments = [
        (target.id, node.value.id)
        for node in ast.walk(function)
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Name)
        for target in node.targets
        if isinstance(target, ast.Name)
    ]
    while (
        new := {left for left, right in assignments if right in receivers} - receivers
    ):
        receivers.update(new)
    return receivers


def test_account_reads_follow_aliases_and_dictionary_access() -> None:
    tree = ast.parse(
        "def sample(user: CurrentUser):\n"
        "    row = user\n"
        "    other = row\n"
        "    return row.status, vars(other)['email'], other.must_change_password\n"
    )
    function = tree.body[0]
    assert isinstance(function, ast.FunctionDef)
    assert _account_receivers(function) == {"user", "row", "other"}
    assert {field for node in ast.walk(function) if (field := _field_read(node))} == {
        "row.status",
        "vars(other)['email']",
        "other.must_change_password",
    }


def test_account_fields_stay_at_the_identity_boundary() -> None:
    app = SERVER_DIR / "app"
    unexpected = []
    for path in sorted(app.rglob("*.py")):
        relative = path.relative_to(app).as_posix()
        if relative.startswith(("core/identity/", "db/migrations/")):
            continue
        non_account = NON_ACCOUNT_READS.get(relative, set())
        tree = ast.parse(path.read_text(encoding="utf-8"))
        account_reads = {
            node
            for function in ast.walk(tree)
            if isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef))
            for receiver in _account_receivers(function)
            for node in ast.walk(function)
            if (field := _field_read(node)) is not None
            and field.partition(".")[0] == receiver
        }
        for node in ast.walk(tree):
            field = _field_read(node)
            if field is not None and (
                field not in non_account or node in account_reads
            ):
                unexpected.append(f"{relative}:{node.lineno}: {field}")
    assert not unexpected, "\n".join(unexpected)


def test_no_account_roles_or_policy_in_server_app_or_web_src() -> None:
    app_dir = SERVER_DIR / "app"
    web_dir = SERVER_DIR.parent / "web" / "src"
    assert web_dir.is_dir()
    offenders: list[str] = []

    source_suffixes = {
        ".py",
        ".json",
        ".yaml",
        ".yml",
        ".ts",
        ".tsx",
        ".js",
        ".mjs",
        ".css",
        ".html",
        ".toml",
    }

    for path in sorted(app_dir.rglob("*")):
        if (
            not path.is_file()
            or "__pycache__" in path.parts
            or path.suffix not in source_suffixes
        ):
            continue
        relative = path.relative_to(app_dir).as_posix()
        if relative.startswith(("db/migrations/", "prompts/")):
            continue
        for lineno, line in enumerate(
            path.read_text(encoding="utf-8").splitlines(), start=1
        ):
            if FORBIDDEN_ROLE_TERMS.search(line):
                offenders.append(f"server/app/{relative}:{lineno}: {line.strip()}")
            if (
                OPERATOR_TERM.search(line)
                and relative not in ALLOWED_OPERATOR_APP_FILES
            ):
                offenders.append(f"server/app/{relative}:{lineno}: {line.strip()}")
            if ROLE_TERM.search(line) and relative not in NON_ACCOUNT_ROLE_APP_FILES:
                offenders.append(f"server/app/{relative}:{lineno}: {line.strip()}")

    for path in sorted(web_dir.rglob("*")):
        if not path.is_file() or path.suffix not in source_suffixes:
            continue
        relative = path.relative_to(web_dir).as_posix()
        for lineno, line in enumerate(
            path.read_text(encoding="utf-8").splitlines(), start=1
        ):
            if FORBIDDEN_ROLE_TERMS.search(line) or OPERATOR_TERM.search(line):
                offenders.append(f"web/src/{relative}:{lineno}: {line.strip()}")
            if ROLE_TERM.search(line) and not WEB_ALLOWED_ROLE_LINE.search(line):
                if relative in {
                    "api/openapi.json",
                    "api/schema.d.ts",
                    "features/assist/FigureCardEditor.tsx",
                    "features/scenes/SceneCompare.tsx",
                }:
                    continue
                offenders.append(f"web/src/{relative}:{lineno}: {line.strip()}")

    assert not offenders, "\n".join(offenders)
