from fastapi import APIRouter


router = APIRouter()


@router.get("/", tags=["operations"])
def api_metadata() -> dict[str, str]:
    return {"name": "IDMERS API", "version": "v1"}
