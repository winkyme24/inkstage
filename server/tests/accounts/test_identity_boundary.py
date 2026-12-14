import ast

from app.core.config import SERVER_DIR

# P3 removes these legacy account reads. Keep each exception as narrow as the
# existing code allows so an account read in a business module fails the test.
LEGACY_ACCOUNT_READS = {
    # The CLI still accepts account identifiers and roles for management commands.
    "cli.py": {
        "args.display_name",
        "args.email",
        "args.role",
        "data.email",
        "profile.display_name",
    },
    # Account audits still record the actor's tier and filter visibility by tier.
    "core/audit.py": {"actor.role", "viewer.role"},
    # The existing account management policy and require() still use role rank.
    "core/permissions.py": {"actor.role", "target.role"},
    # CLI and setup still find accounts by email and enforce admin uniqueness.
    "services/accounts.py": {"User.email", "User.role"},
    # Session issuance checks the enabled state at the shared identity boundary.
    "services/identity.py": {"user.status"},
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
        "row.status",
    },
    "ai/own_keys.py": {"row.status"},
    "ai/providers/claude.py": {"item.role"},
    "ai/providers/compatible.py": {"item.role"},
    "ai/providers/openai_text.py": {"item.role"},
    "ai/router.py": {"action.status", "ctx.role", "pair.slot.status"},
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

ACCOUNT_FIELDS = {
    "role",
    "status",
    "email",
    "must_change_password",
    "password_hash",
    "display_name",
    "created_by_id",
}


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
        if relative.startswith(("core/identity/", "db/migrations/versions/")):
            continue
        legacy = LEGACY_ACCOUNT_READS.get(relative, set())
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
            if (
                field is not None
                and field not in legacy
                and (field not in non_account or node in account_reads)
            ):
                unexpected.append(f"{relative}:{node.lineno}: {field}")
    assert not unexpected, "\n".join(unexpected)
