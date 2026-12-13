import asyncio
import ipaddress
import socket
from urllib.parse import urlsplit

from app.core.errors import AppError

NAT64 = ipaddress.IPv6Network("64:ff9b::/96")


def ipv4_payloads(address: ipaddress.IPv6Address) -> tuple[ipaddress.IPv4Address, ...]:
    if address.sixtofour is not None:
        return (address.sixtofour,)
    if address.teredo is not None:
        return address.teredo
    if address in NAT64:
        return (ipaddress.IPv4Address(int(address) & 0xFFFFFFFF),)
    return ()


def _is_loopback_host(host: str) -> bool:
    name = host.rstrip(".")
    if name in {"localhost", "localhost.localdomain"} or name.endswith(".localhost"):
        return True
    try:
        # The OS can also interpret legacy IPv4 spellings as addresses.
        return ipaddress.IPv4Address(socket.inet_aton(name)).is_loopback
    except OSError:
        return False


def _inspect_outbound_url(
    url: str, allow_private: bool
) -> tuple[str, int, ipaddress.IPv4Address | ipaddress.IPv6Address | None]:
    error = AppError("credentials.invalid_base_url", 422)
    if any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in url):
        raise error
    try:
        parts = urlsplit(url)
        host = parts.hostname
        port = parts.port
    except ValueError:
        raise error from None
    schemes = {"http", "https"} if allow_private else {"https"}
    if (
        parts.scheme not in schemes
        or not host
        or parts.username is not None
        or "?" in url
        or "#" in url
        or "\\" in url
        or "%" in host
        or port == 0
    ):
        raise error

    port = port or (443 if parts.scheme == "https" else 80)
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if not allow_private and _is_loopback_host(host):
            raise error from None
        return host, port, None
    _validate_addresses([address], allow_private)
    return host, port, address


def _validate_addresses(
    addresses: list[ipaddress.IPv4Address | ipaddress.IPv6Address], allow_private: bool
) -> None:
    error = AppError("credentials.invalid_base_url", 422)
    if not addresses:
        raise error
    for address in addresses:
        if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
            address = address.ipv4_mapped
        # The local-development override permits unicast local networks only.
        site_local = (
            isinstance(address, ipaddress.IPv6Address) and address.is_site_local
        )
        if isinstance(address, ipaddress.IPv6Address) and any(
            not item.is_global or item.is_multicast or item.is_reserved
            for item in ipv4_payloads(address)
        ):
            raise error
        if address.is_link_local or address.is_multicast or address.is_unspecified:
            raise error
        if not allow_private and (
            not address.is_global or address.is_reserved or site_local
        ):
            raise error


def validate_outbound_url_offline(url: str, *, allow_private: bool = False) -> None:
    """Check syntax, literal addresses, and known loopback names without DNS."""
    # Ordinary hostnames still need DNS validation when saved and before use.
    _inspect_outbound_url(url, allow_private)


async def validate_outbound_url(
    url: str,
    *,
    allow_private: bool = False,
    dns_timeout: float = 5,
) -> tuple[str, ...]:
    host, port, literal = _inspect_outbound_url(url, allow_private)
    if literal is not None:
        return (str(literal),)
    try:
        async with asyncio.timeout(dns_timeout):
            records = await asyncio.get_running_loop().getaddrinfo(
                host, port, type=socket.SOCK_STREAM
            )
        addresses = [ipaddress.ip_address(record[4][0]) for record in records]
    except (OSError, ValueError, TimeoutError):
        raise AppError("credentials.invalid_base_url", 422) from None
    _validate_addresses(addresses, allow_private)
    return tuple(dict.fromkeys(str(address) for address in addresses))
