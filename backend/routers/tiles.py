import os
import logging
from fastapi import APIRouter, Request, Response

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/tiles", tags=["tiles"])

_OPENAIP_KEY = os.environ.get("OPENAIP_API_KEY")
_OPENAIP_BASE = "https://api.tiles.openaip.net/api/data/openaip"


@router.get("/openaip/{z}/{x}/{y}.png")
async def openaip_tile(z: int, x: int, y: int, request: Request) -> Response:
    """Proxy OpenAIP tile requests so the API key never reaches the browser."""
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
