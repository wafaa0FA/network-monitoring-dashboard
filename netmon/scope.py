"""Authorisation scope: only private/loopback/link-local targets may be monitored by default."""
from __future__ import annotations

import ipaddress
import os
import re
import socket

HOST_RE = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9\-\.]{0,251}[A-Za-z0-9])?$")


class ScopeError(ValueError):
    pass


def _allow_public() -> bool:
    return os.environ.get("NETMON_ALLOW_PUBLIC") == "1"


_DOC_NETS = [ipaddress.ip_network(n) for n in ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24", "2001:db8::/32")]


def is_internal(ip: str) -> bool:
    """Private (RFC 1918 / ULA), loopback or link-local. Documentation ranges are NOT internal networks
    (Python's is_private reports them as private, but they are not addresses of a real lab)."""
    a = ipaddress.ip_address(ip)
    if any(a in n for n in _DOC_NETS):
        return False
    return a.is_private or a.is_loopback or a.is_link_local


def validate_host(host: str) -> str:
    """Return the cleaned host or raise ScopeError. Rejects option-injection and out-of-scope addresses."""
    host = (host or "").strip()
    if not host or host.startswith("-") or len(host) > 253:
        raise ScopeError("invalid host")
    try:
        ipaddress.ip_address(host)
        addrs = [host]
    except ValueError:
        if not HOST_RE.match(host):
            raise ScopeError("invalid host name")
        try:
            addrs = sorted({ai[4][0] for ai in socket.getaddrinfo(host, None)})
        except socket.gaierror as exc:
            raise ScopeError(f"host does not resolve: {host}") from exc
    if not _allow_public():
        outside = [a for a in addrs if not is_internal(a)]
        if outside:
            raise ScopeError(f"{host} resolves to a non-private address ({outside[0]}); monitoring is limited to "
                             "private/loopback ranges unless NETMON_ALLOW_PUBLIC=1 and you are authorised")
    return host
