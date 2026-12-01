from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from autoapplier.infrastructure.db.session import get_session

router = APIRouter(prefix="/health", tags=["health"])


@router.get("/live")
async def live() -> dict:
    return {"status": "ok"}


@router.get("/ready")
async def ready(session: AsyncSession = Depends(get_session)):  # noqa: B008
    try:
        result = await session.execute(
            text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
        )
        version = result.scalar_one_or_none()
    except Exception:
        return JSONResponse(status_code=503, content={"status": "unavailable", "db": False})
    if version is None:
        return JSONResponse(
            status_code=503, content={"status": "unavailable", "db": True, "vector": False}
        )
    return {"status": "ok", "db": True, "vector": version}
