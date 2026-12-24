from fastapi import APIRouter

from app.api.v1.landslide import router as landslide_router


router = APIRouter()
router.include_router(landslide_router)


@router.get("/", tags=["operations"])
def api_metadata() -> dict[str, str]:
    return {"name": "IDMERS API", "version": "v1"}
