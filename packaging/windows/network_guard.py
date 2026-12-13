"""Test-only loopback restriction loaded by Python's site module during CI."""

import ipaddress
import os
import sys
from pathlib import Path

_DESTINATION_EVENTS = {"socket.connect", "socket.sendto"}
_RESOLUTION_EVENTS = {
    "socket.getaddrinfo",
    "socket.gethostbyname",
    "socket.gethostbyaddr",
    "socket.getnameinfo",
}


def refuse_network(event: str, args: tuple[object, ...]) -> None:
    if event in _DESTINATION_EVENTS:
        endpoint = args[1]
    elif event in _RESOLUTION_EVENTS:
        endpoint = args[0]
    else:
        return
    host = endpoint[0] if isinstance(endpoint, tuple) else endpoint
    if event == "socket.getaddrinfo" and host is None:
        return
    if isinstance(host, str):
        try:
            if ipaddress.ip_address(host).is_loopback:
                return
        except ValueError:
            pass
    if marker := os.environ.get("INKSTAGE_TEST_OUTBOUND"):
        Path(marker).touch()
    raise PermissionError("Package acceptance allows loopback only.")


sys.addaudithook(refuse_network)
