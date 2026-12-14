import ast

from app.core.config import SERVER_DIR

# P3 removes these legacy account reads. Keep each exception as narrow as the
# existing code allows so an account read in a business module fails the test.
LEGACY_ACCOUNT_READS = {
    # The CLI still accepts account identifiers and roles for management commands.
    "cli.py": {"args.email", "args.role", "data.email"},
    # Account audits still record the actor's tier and filter visibility by tier.
    "core/audit.py": {"actor.role", "viewer.role"},
    # The existing account management policy and require() still use role rank.
    "core/permissions.py": {"actor.role", "target.role"},
    # The launcher still finds the admin and displays their sign-in identifier.
    "launch.py": {"User.email", "User.role"},
    # CLI and setup still find accounts by email and enforce admin uniqueness.
    "services/accounts.py": {"User.email", "User.role"},
}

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
        "row.role",
    },
    "ai/providers/claude.py": {"item.role"},
    "ai/providers/compatible.py": {"item.role"},
    "ai/providers/openai_text.py": {"item.role"},
    "ai/router.py": {"action.status", "ctx.role", "row.status"},
    "ai/usage_totals.py": {"action_rows.c.status"},
    "api/assist.py": {"AssistRun.status", "run.status", "tool.role"},
    "api/credentials.py": {"row.status"},
    "api/usage.py": {"action.status", "row.role", "row.status"},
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
    "services/scene_budget.py": {"AssistRun.status", "row.status"},
    "services/scene_estimate.py": {"ModelCall.status"},
    "services/scene_generation.py": {"run.status"},
    "services/scene_versions.py": {"run.status", "scene.status"},
    "services/screenplay_outcomes.py": {"run.status"},
}

ACCOUNT_FIELDS = {"role", "status", "email"}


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
    return None


def test_account_fields_stay_at_the_identity_boundary() -> None:
    app = SERVER_DIR / "app"
    unexpected = []
    for path in sorted(app.rglob("*.py")):
        relative = path.relative_to(app).as_posix()
        if relative.startswith(("core/identity/", "db/migrations/versions/")):
            continue
        allowed = LEGACY_ACCOUNT_READS.get(relative, set()) | NON_ACCOUNT_READS.get(
            relative, set()
        )
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (field := _field_read(node)) is not None and field not in allowed:
                unexpected.append(f"{relative}:{node.lineno}: {field}")
    assert not unexpected, "\n".join(unexpected)
