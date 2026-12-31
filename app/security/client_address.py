"""The client address of a request, safe behind reverse proxies (feature adoption Step 3: login throttling).

``X-Forwarded-For`` is written by whoever sends the request, so it is believed ONLY when the request arrives directly from a proxy
listed in ``TRUSTED_PROXY_CIDRS`` (comma-separated networks, e.g. ``127.0.0.1/32,10.0.0.0/8``; empty = no proxy is trusted). The
header is then read from the right: entries added by trusted proxies are skipped, and the first address that is NOT a trusted proxy
is the client. Anything malformed falls back to the direct peer, never to a value the client chose.

Throttling bypasses this closes:
  * a client-written X-Forwarded-For when there is no trusted proxy (ignored: the peer is the client);
  * a spoofed LEFT part of the chain behind a proxy (only the right-most untrusted entry counts, the part a trusted proxy wrote);
  * a second X-Forwarded-For header line (every line is read, in order, as one chain; never only the first line);
  * rotating IPv6 addresses: an IPv6 client is throttled per /64 network (one customer site), not per single address;
  * the same IPv4 client written as an IPv4-mapped IPv6 address (::ffff:a.b.c.d) is the IPv4 address.
Note: uvicorn rewrites request.client from X-Forwarded-For itself when its --proxy-headers option is on (its default trusts
127.0.0.1). Behind a proxy, run uvicorn with --no-proxy-headers and list the proxy in TRUSTED_PROXY_CIDRS, so that ONE rule decides.
"""
from __future__ import annotations

import ipaddress
from functools import lru_cache
from typing import Any

from fastapi import Request

MAX_FORWARDED_ENTRIES = 20
IPV6_PREFIX = 64


@lru_cache(maxsize=32)
def parse_networks(value: str) -> tuple[ipaddress._BaseNetwork, ...]:
    """The trusted proxy networks; raises ValueError on any malformed entry (start-up refuses it)."""
    networks = []
    for part in (value or "").split(","):
        part = part.strip()
        if part:
            networks.append(ipaddress.ip_network(part, strict=False))
    return tuple(networks)


def _ip(value: str) -> ipaddress._BaseAddress | None:
    try:
        address = ipaddress.ip_address(value.strip().strip("[]"))
    except ValueError:
        return None
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        return address.ipv4_mapped
    return address


def _trusted(address: ipaddress._BaseAddress | None, networks) -> bool:
    return address is not None and any(address.version == network.version and address in network for network in networks)


def throttle_key(address: ipaddress._BaseAddress) -> str:
    """The throttling key of an address: the address itself (IPv4) or its /64 network (IPv6)."""
    if isinstance(address, ipaddress.IPv6Address):
        return str(ipaddress.ip_network(f"{address}/{IPV6_PREFIX}", strict=False))
    return str(address)


def _forwarded_chain(request: Request) -> list[str]:
    headers = request.headers
    lines = headers.getlist("x-forwarded-for") if hasattr(headers, "getlist") else [headers.get("x-forwarded-for", "")]
    entries = [entry.strip() for line in lines if line for entry in line.split(",")]
    return [entry for entry in entries if entry]


def client_address(request: Request, trusted_proxy_cidrs: str = "") -> str:
    """The throttling key of the client (see the module text). Never raises."""
    client: Any = request.client
    peer_text = (client.host if client is not None and client.host else "unknown")[:64]
    peer = _ip(peer_text)
    peer_key = throttle_key(peer) if peer is not None else peer_text
    try:
        networks = parse_networks(trusted_proxy_cidrs)
    except ValueError:
        return peer_key
    if not networks or not _trusted(peer, networks):
        return peer_key
    # only the right-most entries matter (the ones trusted proxies wrote); a long, client-padded left part is cut off
    entries = _forwarded_chain(request)[-MAX_FORWARDED_ENTRIES:]
    for entry in reversed(entries):
        address = _ip(entry)
        if address is None:
            return peer_key                              # malformed chain: do not guess
        if not _trusted(address, networks):
            return throttle_key(address)
    if entries:
        return throttle_key(_ip(entries[0]))             # every hop is a trusted proxy: the request started inside the trusted network
    return peer_key
