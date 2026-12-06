from collections.abc import Awaitable, Callable
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Protocol
from uuid import UUID

import yaml
from fastapi import Depends, Request

from app.core.errors import AppError


class Role(StrEnum):
    ADMIN = "admin"
    SUPER_ADMIN = "super_admin"
    OPERATOR = "operator"
    USER = "user"

    @property
    def rank(self) -> int:
        return {Role.ADMIN: 4, Role.SUPER_ADMIN: 3, Role.OPERATOR: 2, Role.USER: 1}[
            self
        ]

    def __lt__(self, other: str) -> bool:
        if not isinstance(other, Role):
            raise TypeError("Role ordering requires two Role values")
        return self.rank < other.rank

    def __le__(self, other: str) -> bool:
        if not isinstance(other, Role):
            raise TypeError("Role ordering requires two Role values")
        return self.rank <= other.rank

    def __gt__(self, other: str) -> bool:
        if not isinstance(other, Role):
            raise TypeError("Role ordering requires two Role values")
        return self.rank > other.rank

    def __ge__(self, other: str) -> bool:
        if not isinstance(other, Role):
            raise TypeError("Role ordering requires two Role values")
        return self.rank >= other.rank


class Account(Protocol):
    id: UUID
    role: Role


def can_act_on(actor: Account, target: Account) -> bool:
    return actor.id != target.id and target.role < actor.role


def can_grant(actor: Account, role: Role) -> bool:
    return role < actor.role


def check_mutable(actor: Account | None, target: Account) -> None:
    if target.role == Role.ADMIN or (
        actor is not None and not can_act_on(actor, target)
    ):
        raise AppError("permission_denied", 403)


def check_grant(actor: Account | None, role: Role) -> None:
    if role == Role.ADMIN or (actor is not None and not can_grant(actor, role)):
        raise AppError("permission_denied", 403)


def check_admin_creation(actor: Account | None, role: Role) -> None:
    if actor is not None or role != Role.ADMIN:
        raise AppError("permission_denied", 403)


def password_reset_requires_change(target: Account) -> bool:
    return target.role != Role.ADMIN


PERMISSIONS = frozenset({"manage_operators", "manage_users", "view_global_usage"})


class Policy:
    def __init__(self, grants: dict[Role, frozenset[str]]) -> None:
        self.grants = grants

    def allows(self, role: Role, permission: str) -> bool:
        if permission not in PERMISSIONS:
            return False
        return role == Role.ADMIN or permission in self.grants.get(role, frozenset())


def load_policy(path: Path) -> Policy:
    try:
        data = yaml.safe_load(path.read_text("utf-8"))
    except (OSError, yaml.YAMLError):
        raise ValueError("Policy file could not be read as YAML") from None
    if not isinstance(data, dict):
        raise ValueError("Policy must map roles to permission lists")
    grants: dict[Role, frozenset[str]] = {}
    for key, value in data.items():
        if key not in {role.value for role in Role}:
            raise ValueError("Policy contains an unknown role")
        role = Role(key)
        if role == Role.ADMIN:
            raise ValueError("Policy must not mention admin")
        if not isinstance(value, list) or not all(
            isinstance(item, str) and item in PERMISSIONS for item in value
        ):
            raise ValueError("Policy contains an unknown permission or invalid list")
        if role == Role.USER and value:
            raise ValueError("Policy cannot grant permissions to user")
        grants[role] = frozenset(value)
    operators = grants.get(Role.OPERATOR, frozenset())
    if not operators <= grants.get(Role.SUPER_ADMIN, frozenset()):
        raise ValueError("Operator permissions must be a subset of super_admin")
    if "manage_operators" in operators:
        raise ValueError("Operators cannot manage their own tier")
    return Policy(grants)


def require(permission: str) -> Callable[..., Awaitable[None]]:
    if permission not in PERMISSIONS:
        raise ValueError("Unknown permission")
    from app.core.auth import get_current_user

    async def dependency(
        request: Request, actor: Annotated[Account, Depends(get_current_user)]
    ) -> None:
        policy: Policy = request.app.state.policy
        if not policy.allows(actor.role, permission):
            raise AppError("permission_denied", 403)

    return dependency
