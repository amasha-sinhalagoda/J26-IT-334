from pathlib import Path

from app.schemas.landslide import ExpandedLandslideFeatures, LandslideFeatures
from app.services.components.landslide import LandslideModelService


MODEL_BUNDLE = (
    Path(__file__).resolve().parents[3]
    / "model"
    / "cp_landslide"
    / "artifacts"
    / "final_model"
    / "1.0.0"
    / "model_bundle.joblib"
)
EXPANDED_MODEL_BUNDLE = MODEL_BUNDLE.parents[1] / "2.0.0" / "model_bundle.joblib"


def test_real_bundle_integrity_and_prediction() -> None:
    service = LandslideModelService(MODEL_BUNDLE)
    example = service.bundle_path.parent / "example_request.json"
    import json

    values = json.loads(example.read_text(encoding="utf-8"))["features"]
    result = service.predict(LandslideFeatures(**values))

    assert service.identity["version"] == "1.0.0"
    assert 0 <= result["raw_probability"] <= 1
    assert 0 <= result["calibrated_probability"] <= 1
    assert isinstance(result["risk_detected"], bool)

    explanation = service.explain(LandslideFeatures(**values))
    assert explanation["explanation_scope"] == "environmental_soil_only"
    assert len(explanation["factors"]) == 10
    assert abs(sum(item["absolute_share"] for item in explanation["factors"]) - 1) < 1e-9
    assert explanation["factor_attribution"]["human_induced_absolute_share"] == 0


def test_expanded_bundle_grouped_attribution() -> None:
    service = LandslideModelService(EXPANDED_MODEL_BUNDLE)
    example = service.bundle_path.parent / "example_request.json"
    import json

    values = json.loads(example.read_text(encoding="utf-8"))["features"]
    typed_features = ExpandedLandslideFeatures(**values)
    result = service.predict(typed_features)
    explanation = service.explain(typed_features)

    assert service.identity["version"] == "2.0.0"
    assert 0 <= result["calibrated_probability"] <= 1
    assert explanation["explanation_scope"] == "environmental_and_human_proxies"
    shares = explanation["factor_attribution"]
    assert 0 < shares["human_induced_absolute_share"] < 1
    assert abs(
        shares["environmental_absolute_share"]
        + shares["human_induced_absolute_share"]
        - 1
    ) < 1e-9
    assert any(item["group"].startswith("human_induced.") for item in explanation["factors"])
