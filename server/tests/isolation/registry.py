from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from functools import cache
from importlib.metadata import EntryPoints
from importlib.metadata import entry_points as installed_entry_points
from typing import Protocol
from uuid import UUID

from httpx import AsyncClient, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ownership import OwnedMixin
from app.db.models import User


@cache
def entry_points(*, group: str) -> EntryPoints:
    # Installed wheels are fixed for the pytest process. Tests can still replace
    # this discovery hook when checking synthetic contributions.
    return installed_entry_points(group=group)


class AccountFactory(Protocol):
    async def __call__(
        self, *, management: bool = False, locale: str = "en"
    ) -> User: ...


class IdentityFixture(Protocol):
    async def create_account(
        self, session: AsyncSession, *, management: bool, locale: str
    ) -> User: ...

    async def sign_in(self, client: AsyncClient, user_id: UUID) -> Response: ...


@dataclass(frozen=True)
class Resource:
    collection: str
    item: str
    create_body: dict[str, object]
    changes: dict[str, object]
    item_methods: tuple[str, ...] = ("PATCH", "DELETE")
    parent: Callable[[AsyncClient], Awaitable[UUID]] | None = None
    extra_reads: tuple[str, ...] = ()
    collection_key: str | None = None
    collection_posts: tuple[tuple[str, dict[str, object]], ...] = ()
    item_posts: tuple[tuple[str, dict[str, object]], ...] = ()
    delete_params: dict[str, int] | None = None
    create_status: int = 201

    @property
    def routes(self) -> set[tuple[str, str]]:
        return {
            ("GET", self.collection),
            ("POST", self.collection),
            *((method, self.item) for method in self.item_methods),
            *(("GET", path) for path in self.extra_reads),
            *(("POST", path) for path, _ in self.collection_posts + self.item_posts),
        }


@dataclass(frozen=True)
class IsolationContribution:
    resources: Mapping[type[OwnedMixin], Resource]
    route_allow_list: Mapping[tuple[str, str], str]
    account_tables: Mapping[str, str] = field(default_factory=dict)
    identity: IdentityFixture | None = None
    identity_provider: str | None = None


def extension_contributions() -> IsolationContribution:
    resources: dict[type[OwnedMixin], Resource] = {}
    routes: dict[tuple[str, str], str] = {}
    account_tables: dict[str, str] = {}
    identity: IdentityFixture | None = None
    provider: str | None = None
    for entry in entry_points(group="inkstage.extension_tests"):
        exported = entry.load()
        contribution = exported() if callable(exported) else exported
        assert isinstance(contribution, IsolationContribution)
        assert not resources.keys() & contribution.resources.keys()
        assert not routes.keys() & contribution.route_allow_list.keys()
        assert all(contribution.route_allow_list.values())
        assert not account_tables.keys() & contribution.account_tables.keys()
        for table, reason in contribution.account_tables.items():
            prefix = f"x_{entry.name}_"
            assert table.startswith(prefix) and len(table) > len(prefix)
            assert reason.strip(), f"{table} needs an account infrastructure reason"
        if contribution.identity is not None:
            assert identity is None, "Supply one isolation identity fixture"
            identity, provider = contribution.identity, entry.name
        resources.update(contribution.resources)
        routes.update(contribution.route_allow_list)
        account_tables.update(contribution.account_tables)
    return IsolationContribution(resources, routes, account_tables, identity, provider)
