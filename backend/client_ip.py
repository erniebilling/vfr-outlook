"""
Real client IP and location for requests arriving through Cloudflare Tunnel.

Public traffic reaches the backend via the cloudflared pods, so the TCP peer
(``request.client.host``) is always a cloudflared pod IP. Cloudflare passes the
visitor's real address in ``CF-Connecting-IP`` and its location in ``CF-IPCountry``
(plus ``CF-IPCity`` / ``CF-IPLatitude`` / … when the "Add visitor location
headers" managed transform is enabled in the Cloudflare dashboard).

Those headers are only trusted when the peer is one of the cloudflared pods.
The backend is also reachable directly on the LAN (LoadBalancer / ingress), and
trusting the headers from any peer would let a LAN client spoof its IP — e.g. to
dodge the tile rate limit. Cloudflared pod IPs are discovered by resolving a
headless Service (``TRUSTED_PROXY_HOSTS``), refreshed in the background.
"""

import asyncio
import ipaddress
import logging
import os
import socket
from dataclasses import dataclass

from starlette.requests import Request

_log = logging.getLogger(__name__)

# Comma-separated hostnames whose resolved IPs are trusted to set CF-* headers.
# Unset (local dev) → no proxy is trusted and the TCP peer is used as-is.
_TRUSTED_HOSTS = [
    h.strip() for h in os.environ.get("TRUSTED_PROXY_HOSTS", "").split(",") if h.strip()
]
_REFRESH_SECONDS = float(os.environ.get("TRUSTED_PROXY_REFRESH_SECONDS", "15"))

_trusted_ips: frozenset[str] = frozenset()


@dataclass(frozen=True)
class ClientInfo:
    ip: str
    via_cloudflare: bool
    country: str | None = None
    region: str | None = None
    city: str | None = None
    latitude: float | None = None
    longitude: float | None = None


async def _resolve(host: str) -> set[str]:
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    return {info[4][0] for info in infos}


async def refresh_trusted_proxies() -> None:
    """Re-resolve TRUSTED_PROXY_HOSTS. On failure the previous set is kept."""
    global _trusted_ips
    if not _TRUSTED_HOSTS:
        return
    ips: set[str] = set()
    for host in _TRUSTED_HOSTS:
        try:
            ips |= await _resolve(host)
        except OSError as exc:
            _log.warning("could not resolve trusted proxy host %s: %s", host, exc)
            return
    if ips != _trusted_ips:
        _log.warning("trusted proxy IPs updated: %s", sorted(ips))
    _trusted_ips = frozenset(ips)


async def trusted_proxy_refresher() -> None:
    """Background task: keep the trusted proxy IP set current as pods roll."""
    while True:
        await refresh_trusted_proxies()
        await asyncio.sleep(_REFRESH_SECONDS)


def _valid_ip(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return str(ipaddress.ip_address(value.strip()))
    except ValueError:
        return None


def _float(value: str | None) -> float | None:
    try:
        return float(value) if value else None
    except ValueError:
        return None


def _country(value: str | None) -> str | None:
    # Cloudflare uses XX for unknown and T1 for Tor; report both as-is except
    # empty values. Upper-case so Grafana's country gazetteer lookup matches.
    return value.strip().upper() if value and value.strip() else None


def client_info(request: Request) -> ClientInfo:
    peer = request.client.host if request.client else "unknown"
    if peer in _trusted_ips:
        cf_ip = _valid_ip(request.headers.get("cf-connecting-ip"))
        if cf_ip:
            h = request.headers
            return ClientInfo(
                ip=cf_ip,
                via_cloudflare=True,
                country=_country(h.get("cf-ipcountry")),
                region=h.get("cf-region-code") or h.get("cf-region") or None,
                city=h.get("cf-ipcity") or None,
                latitude=_float(h.get("cf-iplatitude")),
                longitude=_float(h.get("cf-iplongitude")),
            )
    return ClientInfo(ip=peer, via_cloudflare=False)


def client_ip(request: Request) -> str:
    """slowapi key_func: rate-limit by the real client IP."""
    return client_info(request).ip
