import asyncio
import ipaddress
import socket
from urllib.parse import urlsplit

from app.core.errors import AppError


async def validate_outbound_url(url: str, *, allow_private: bool = False) -> None:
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

    try:
        addresses = [ipaddress.ip_address(host)]
    except ValueError:
        try:
            records = await asyncio.get_running_loop().getaddrinfo(
                host,
                port or (443 if parts.scheme == "https" else 80),
                type=socket.SOCK_STREAM,
            )
            addresses = [ipaddress.ip_address(record[4][0]) for record in records]
        except (OSError, ValueError, UnicodeError):
            raise error from None
    if not addresses:
        raise error
    for address in addresses:
        if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
            address = address.ipv4_mapped
        # The local-development override permits unicast local networks only.
        site_local = (
            isinstance(address, ipaddress.IPv6Address) and address.is_site_local
        )
        if address.is_multicast or address.is_unspecified:
            raise error
        if not allow_private and (
            not address.is_global or address.is_reserved or site_local
        ):
            raise error
