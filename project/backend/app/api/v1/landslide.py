from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.schemas.landslide import (
    LandslideAssessmentRequest,
    LandslideAssessmentResponse,
    LandslideExplanationResponse,
    LandslideModelInfo,
    LandslidePredictionRequest,
    LandslidePredictionResponse,
)
from app.services.components.landslide_features import (
    FeatureEngineeringError,
    LandslideFeatureProvider,
    get_landslide_feature_provider,
)
from app.db.session import get_db
from app.repositories.landslide_assessments import LandslideAssessmentRepository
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


def feature_provider_dependency() -> LandslideFeatureProvider:
    try:
        return get_landslide_feature_provider()
    except (OSError, ValueError, FeatureEngineeringError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The landslide feature data is unavailable.",
        ) from exc


def assessment_repository_dependency(
    session: Session = Depends(get_db),
) -> LandslideAssessmentRepository:
    return LandslideAssessmentRepository(session)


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
    except (ModelArtifactError, KeyError) as exc:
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
    except (ModelArtifactError, KeyError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The landslide explanation service could not produce a valid attribution.",
        ) from exc
    return {"request_id": uuid4(), "component": "landslide", **explanation}


@router.post("/assess", response_model=LandslideAssessmentResponse)
def assess_landslide(
    request: LandslideAssessmentRequest,
    service: LandslideModelService = Depends(service_dependency),
    provider: LandslideFeatureProvider = Depends(feature_provider_dependency),
    repository: LandslideAssessmentRepository = Depends(
        assessment_repository_dependency
    ),
) -> dict:
    request_id = uuid4()
    try:
        generated, sources, feature_warnings = provider.build(
            request.latitude,
            request.longitude,
            request.assessment_date,
        )
        explanation = service.explain(generated)
    except FeatureEngineeringError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except (ModelArtifactError, KeyError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The landslide assessment service could not produce a result.",
        ) from exc
    try:
        assessment_id, prediction_id = repository.save_completed(
            request_id=request_id,
            latitude=request.latitude,
            longitude=request.longitude,
            assessment_date=request.assessment_date,
            generated_features=generated.model_dump(),
            feature_sources=sources,
            feature_warnings=feature_warnings,
            explanation=explanation,
        )
    except SQLAlchemyError as exc:
        repository.session.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The assessment was calculated but could not be recorded safely.",
        ) from exc
    return {
        "request_id": request_id,
        "component": "landslide",
        **explanation,
        "assessment_id": assessment_id,
        "prediction_id": prediction_id,
        "latitude": request.latitude,
        "longitude": request.longitude,
        "assessment_date": request.assessment_date,
        "generated_features": generated.model_dump(),
        "feature_sources": sources,
        "feature_warnings": feature_warnings,
    }
