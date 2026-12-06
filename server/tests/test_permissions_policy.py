from collections.abc import Callable
from dataclasses import dataclass
from operator import ge, gt, le, lt
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from app.core.config import SERVER_DIR, Settings
from app.core.permissions import PERMISSIONS, Role, can_act_on, can_grant, load_policy
from app.main import create_app


@dataclass
class Actor:
    id: UUID
    role: Role


@pytest.mark.parametrize("actor_role", list(Role))
@pytest.mark.parametrize("target_role", list(Role))
def test_all_role_pairs(actor_role: Role, target_role: Role) -> None:
    actor = Actor(uuid4(), actor_role)
    target = Actor(uuid4(), target_role)
    expected = target_role.rank < actor_role.rank
    assert can_act_on(actor, target) is expected
    assert can_grant(actor, target_role) is expected
    assert not can_act_on(actor, Actor(actor.id, target_role))


@pytest.mark.parametrize("compare", [lt, le, gt, ge])
def test_role_ordering_rejects_plain_strings(
    compare: Callable[[str, str], bool],
) -> None:
    for left, right in [(Role.ADMIN, "user"), ("super_admin", Role.USER)]:
        with pytest.raises(TypeError, match="Role ordering requires two Role values"):
            compare(left, right)


def test_ordered_enum_and_default_policy() -> None:
    assert sorted(Role) == [Role.USER, Role.OPERATOR, Role.SUPER_ADMIN, Role.ADMIN]
    policy = load_policy(SERVER_DIR / "config/policy.yaml")
    for permission in PERMISSIONS:
        assert policy.allows(Role.ADMIN, permission)
        assert policy.allows(Role.SUPER_ADMIN, permission)
        assert not policy.allows(Role.USER, permission)
        assert policy.allows(Role.OPERATOR, permission) is (
            permission != "manage_operators"
        )
    assert not policy.allows(Role.ADMIN, "read_other_content")


@pytest.mark.parametrize(
    "source",
    [
        "unknown: []",
        "super_admin: [unknown_permission]",
        "user: [manage_users]",
        "admin: []",
        "super_admin: []\noperator: [manage_users]",
        "super_admin: [manage_operators]\noperator: [manage_operators]",
        "- not-a-mapping",
        "operator: not-a-list",
    ],
)
async def test_bad_policy_blocks_startup(
    source: str, settings: Settings, tmp_path: Path
) -> None:
    policy = tmp_path / "bad.yaml"
    policy.write_text(source, encoding="utf-8")
    settings.policy_file = policy
    app = create_app(settings)
    with pytest.raises(ValueError, match="Policy|Operator|Operators"):
        async with app.router.lifespan_context(app):
            pytest.fail("Invalid policy must not start")


async def test_missing_policy_blocks_startup(
    settings: Settings, tmp_path: Path
) -> None:
    settings.policy_file = tmp_path / "missing.yaml"
    app = create_app(settings)
    with pytest.raises(ValueError, match="Policy"):
        async with app.router.lifespan_context(app):
            pytest.fail("Missing policy must not start")
