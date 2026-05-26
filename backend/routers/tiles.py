import os
import logging
from fastapi import APIRouter, Request, Response
from slowapi import Limiter
from slowapi.util import get_remote_address

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/tiles", tags=["tiles"])

_OPENAIP_KEY = os.environ.get("OPENAIP_API_KEY")
_OPENAIP_BASE = "https://api.tiles.openaip.net/api/data/openaip"

# Allowed origins for the Referer check — production domain plus local dev.
# Extend this list if you add more frontend origins.
_TILE_ORIGINS = {
    origin.rstrip("/")
    for origin in [
        "https://vfr-outlook.broken-top.com",
        "http://localhost:5173",
        "http://localhost:3000",
    ]
}

# Rate limit: 300 tile requests per minute per IP.
# A typical map view loads ~12 tiles; 300/min allows ~25 full reloads/min
# before throttling, which is well above any legitimate interactive use.
_RATE_LIMIT = "300/minute"

# Re-use the app-level limiter registered in main.py.
_limiter = Limiter(key_func=get_remote_address)


def _referer_allowed(request: Request) -> bool:
    """Return True if the request Referer header matches an allowed origin."""
    referer = request.headers.get("referer") or request.headers.get("origin", "")
    # Strip path — we only check the origin portion.
    for allowed in _TILE_ORIGINS:
        if referer.startswith(allowed):
            return True
    return False


@router.get("/openaip/{z}/{x}/{y}.png")
@_limiter.limit(_RATE_LIMIT)
async def openaip_tile(z: int, x: int, y: int, request: Request) -> Response:
    """Proxy OpenAIP tile requests so the API key never reaches the browser.

    Two layers of abuse protection:
    - Referer check: rejects requests not originating from an allowed frontend
      origin (blocks direct hotlinking / scripted scraping).
    - Rate limit: 300 req/min per IP via slowapi, returning 429 on excess.
    """
    if not _referer_allowed(request):
        logger.warning(
            "tile request rejected: bad referer %r from %s",
            request.headers.get("referer") or request.headers.get("origin", ""),
            request.client.host if request.client else "unknown",
        )
        return Response(status_code=403)

    if not _OPENAIP_KEY:
        logger.warning("OPENAIP_API_KEY not set — returning empty tile")
        return Response(status_code=204)

    url = f"{_OPENAIP_BASE}/{z}/{x}/{y}.png?apiKey={_OPENAIP_KEY}"
    http_client = request.app.state.http_client
    upstream = await http_client.get(url)

    if upstream.status_code != 200:
        return Response(status_code=upstream.status_code)

    return Response(
        content=upstream.content,
        media_type="image/png",
        headers={
            # Tiles are static — cache aggressively at the browser and any CDN.
            "Cache-Control": "public, max-age=86400, stale-while-revalidate=3600",
        },
    )
