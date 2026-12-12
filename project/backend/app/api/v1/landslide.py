from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, status

from app.schemas.landslide import (
    LandslideExplanationResponse,
    LandslideModelInfo,
    LandslidePredictionRequest,
    LandslidePredictionResponse,
)
from app.services.components.landslide import (
    LandslideModelService,
    ModelArtifactError,
    get_landslide_service,
)


router = APIRouter(prefix="/landslide", tags=["landslide"])


def service_dependency() -> LandslideModelService:
    try:
        return get_landslide_service()
    except (OSError, ValueError, ModelArtifactError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The landslide model is unavailable or failed integrity validation.",
        ) from exc


@router.get("/model", response_model=LandslideModelInfo)
def model_info(service: LandslideModelService = Depends(service_dependency)) -> dict:
    return {
        "model": service.identity,
        "feature_names": service.features,
        "development_threshold": service.threshold,
        "intended_use": "Research decision support for landslide susceptibility.",
        "production_ready": False,
    }


@router.post("/predict", response_model=LandslidePredictionResponse)
def predict_landslide(
    request: LandslidePredictionRequest,
    service: LandslideModelService = Depends(service_dependency),
) -> dict:
    try:
        prediction = service.predict(request.features)
    except ModelArtifactError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The landslide model could not produce a valid prediction.",
        ) from exc
    return {"request_id": uuid4(), "component": "landslide", **prediction}


@router.post("/explain", response_model=LandslideExplanationResponse)
def explain_landslide(
    request: LandslidePredictionRequest,
    service: LandslideModelService = Depends(service_dependency),
) -> dict:
    try:
        explanation = service.explain(request.features)
    except ModelArtifactError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The landslide explanation service could not produce a valid attribution.",
        ) from exc
    return {"request_id": uuid4(), "component": "landslide", **explanation}
