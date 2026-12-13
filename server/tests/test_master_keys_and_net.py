import asyncio
import socket

import pytest

from app.core.config import Settings
from app.core.crypto import MasterKeyError, generate_master_key, master_keyring
from app.core.errors import AppError
from app.core.net import validate_outbound_url, validate_outbound_url_offline
from app.main import create_app


@pytest.mark.parametrize("keys", [None, "", "malformed", "comma,"])
async def test_invalid_master_keys_prevent_startup(
    settings: Settings, keys: str | None
) -> None:
    settings.master_keys = keys
    app = create_app(settings)
    with pytest.raises(MasterKeyError, match="INKSTAGE_MASTER_KEYS"):
        async with app.router.lifespan_context(app):
            pytest.fail("Invalid master keys must prevent startup")


def test_every_master_key_is_validated() -> None:
    with pytest.raises(MasterKeyError, match="INKSTAGE_MASTER_KEYS") as error:
        master_keyring(f"{generate_master_key()},bad-key-value")
    assert "bad-key-value" not in str(error.value)


@pytest.fixture
async def dns(monkeypatch: pytest.MonkeyPatch) -> None:
    records = {
        "localhost": ["127.0.0.1", "::1"],
        "private.example.test": ["10.0.0.8"],
        "public.example.test": ["8.8.8.8", "2606:4700:4700::1111"],
        "mixed.example.test": ["8.8.8.8", "fd00::1"],
    }

    async def resolve(host: str, port: int, **kwargs: object) -> list[tuple]:
        if host not in records:
            raise socket.gaierror("invented resolver error")
        return [
            (
                socket.AF_INET6 if ":" in addr else socket.AF_INET,
                socket.SOCK_STREAM,
                0,
                "",
                (addr, port),
            )
            for addr in records[host]
        ]

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", resolve)


@pytest.mark.parametrize(
    "url",
    [
        "http://public.example.test/v1",
        "https://localhost",
        "https://127.0.0.1",
        "https://10.0.0.1",
        "https://[::1]",
        "https://private.example.test",
        "https://mixed.example.test",
        "https://[::ffff:127.0.0.1]",
    ],
)
async def test_default_denies_local_or_http_but_override_allows(
    url: str, dns: None
) -> None:
    with pytest.raises(AppError, match="credentials.invalid_base_url"):
        await validate_outbound_url(url)
    await validate_outbound_url(url, allow_private=True)


@pytest.mark.parametrize(
    "url",
    [
        "file:///tmp/sample",
        "https://",
        "https://unknown.example.test",
        "https://user:pass@public.example.test",
        "https://public.example.test/?key=sample",
        "https://public.example.test/#sample",
        "https://224.0.0.1",
        "https://[ff02::1]",
    ],
)
async def test_override_still_rejects_unsafe_url(url: str, dns: None) -> None:
    with pytest.raises(AppError, match="credentials.invalid_base_url"):
        await validate_outbound_url(url, allow_private=True)


async def test_all_public_dns_answers_are_allowed(dns: None) -> None:
    await validate_outbound_url("https://public.example.test/v1")


@pytest.mark.parametrize(
    ("host", "allow_private", "address"),
    [
        ("10.1", False, None),
        ("10.1.", False, None),
        ("127.0.0.1..", False, None),
        ("localhost..", True, None),
        ("0x0a000001", False, None),
        ("012.0.0.1", False, None),
        ("127.1", False, None),
        ("10.1", True, "10.0.0.1"),
        ("0", False, None),
        ("0", True, None),
        ("169.254.1", True, None),
        ("999.1", True, None),
        ("8.8.2056", False, "8.8.8.8"),
    ],
)
async def test_numeric_hosts_have_the_same_offline_and_full_policy(
    host: str, allow_private: bool, address: str | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def unexpected_dns(*args: object, **kwargs: object) -> None:
        pytest.fail("Numeric host reached DNS")

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", unexpected_dns)
    url = f"https://{host}"
    if address is None:
        with pytest.raises(AppError, match="credentials.invalid_base_url"):
            validate_outbound_url_offline(url, allow_private=allow_private)
        with pytest.raises(AppError, match="credentials.invalid_base_url"):
            await validate_outbound_url(url, allow_private=allow_private)
    else:
        validate_outbound_url_offline(url, allow_private=allow_private)
        assert await validate_outbound_url(url, allow_private=allow_private) == (
            address,
        )


@pytest.mark.parametrize(
    "url",
    [
        "http://169.254.169.254",
        "http://[fe80::1]",
        "https://[2002:a00:1::1]",
        "https://[64:ff9b::a00:1]",
        "https://[2001:0:808:808:0:0:f5ff:fffe]",
    ],
)
async def test_embedded_private_and_link_local_never_escape(url: str) -> None:
    for allow in (False, True):
        with pytest.raises(AppError, match="credentials.invalid_base_url"):
            await validate_outbound_url(url, allow_private=allow)


async def test_dns_timeout_is_invalid_url(monkeypatch: pytest.MonkeyPatch) -> None:
    async def wait_forever(*args: object, **kwargs: object) -> None:
        await asyncio.Event().wait()

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", wait_forever)
    with pytest.raises(AppError, match="credentials.invalid_base_url"):
        await validate_outbound_url("https://public.example.test", dns_timeout=0.01)
