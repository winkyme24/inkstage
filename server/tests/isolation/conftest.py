import pytest

from tests.accounts.conftest import account_db, account_factory, passwords
from tests.test_identities import IsolationIdentity, install_identity

__all__ = ["account_db", "account_factory", "passwords"]


@pytest.fixture(autouse=True)
def test_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    install_identity(monkeypatch, IsolationIdentity)
