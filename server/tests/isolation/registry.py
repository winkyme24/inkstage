from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from importlib.metadata import entry_points
from uuid import UUID

from httpx import AsyncClient

from app.core.ownership import OwnedMixin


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


def extension_contributions() -> IsolationContribution:
    resources: dict[type[OwnedMixin], Resource] = {}
    routes: dict[tuple[str, str], str] = {}
    for entry in entry_points(group="inkstage.extension_tests"):
        exported = entry.load()
        contribution = exported() if callable(exported) else exported
        assert isinstance(contribution, IsolationContribution)
        assert not resources.keys() & contribution.resources.keys()
        assert not routes.keys() & contribution.route_allow_list.keys()
        assert all(contribution.route_allow_list.values())
        resources.update(contribution.resources)
        routes.update(contribution.route_allow_list)
    return IsolationContribution(resources, routes)
