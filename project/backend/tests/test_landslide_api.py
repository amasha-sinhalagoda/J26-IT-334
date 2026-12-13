from fastapi.testclient import TestClient

from app.api.v1.landslide import (
    assessment_repository_dependency,
    feature_provider_dependency,
    service_dependency,
)
from app.schemas.landslide import ExpandedLandslideFeatures
from app.main import app


FEATURES = {
    "soil_clay_0_30": 25.0,
    "soil_sand_0_30": 35.0,
    "soil_silt_0_30": 40.0,
    "soil_oc_0_30": 2.0,
    "soil_ph_0_30": 5.5,
    "soil_bd_0_30": 1.2,
    "soil_awc_0_30": 0.2,
    "soil_clay_gradient": 5.0,
    "soil_cec_0_30": 14.0,
    "soil_clay_60_100": 30.0,
}


class FakeLandslideService:
    identity = {"name": "test-landslide", "version": "test"}
    features = list(FEATURES)
    threshold = 0.2

    def predict(self, features):
        return {
            "model": self.identity,
            "raw_probability": 0.4,
            "calibrated_probability": 0.3,
            "development_threshold": self.threshold,
            "risk_detected": True,
            "out_of_range_features": [],
            "warnings": ["research model"],
        }

    def explain(self, features):
        return {
            **self.predict(features),
            "explanation_method": "TreeSHAP test",
            "explanation_scope": "environmental_soil_only",
            "baseline_log_odds": -1.0,
            "model_output_log_odds": -0.5,
            "factor_attribution": {
                "environmental_signed_total": 0.5,
                "human_induced_signed_total": 0.0,
                "environmental_absolute_share": 1.0,
                "human_induced_absolute_share": 0.0,
            },
            "factors": [
                {
                    "feature": "soil_clay_0_30",
                    "group": "environmental.soil",
                    "value": features.soil_clay_0_30,
                    "shap_value": 0.5,
                    "absolute_share": 1.0,
                    "direction": "increased_risk",
                }
            ],
            "explanation_warning": "Attribution is not causality.",
        }


def fake_service() -> FakeLandslideService:
    return FakeLandslideService()


class FakeFeatureProvider:
    def build(self, latitude, longitude, assessment_date):
        expanded = {
            **FEATURES,
            "elevation_m": 1200.0,
            "slope_deg": 32.0,
            "terrain_flat": 0.0,
            "aspect_sin": 0.5,
            "aspect_cos": 0.866,
            "rain_1d_mm": 12.0,
            "rain_3d_mm": 30.0,
            "rain_7d_mm": 75.0,
            "rain_14d_mm": 110.0,
            "rain_30d_mm": 180.0,
            "max_daily_rain_7d_mm": 25.0,
            "rainfall_days_7d": 5.0,
            "road_nearest_m": 80.0,
            "road_density_250m_km_per_km2": 3.0,
            "road_density_500m_km_per_km2": 2.0,
            "drainage_nearest_m": 300.0,
            "drainage_density_250m_km_per_km2": 0.5,
            "drainage_density_500m_km_per_km2": 0.8,
        }
        return (
            ExpandedLandslideFeatures(**expanded),
            {"soil": "test", "terrain": "test", "rainfall": "test", "roads_and_drainage": "test"},
            ["test proxy warning"],
        )


def fake_feature_provider() -> FakeFeatureProvider:
    return FakeFeatureProvider()


class FakeAssessmentRepository:
    def save_completed(self, **kwargs):
        from uuid import UUID

        assert kwargs["explanation"]["model"]["version"] == "test"
        return (
            UUID("11111111-1111-1111-1111-111111111111"),
            UUID("22222222-2222-2222-2222-222222222222"),
        )


def fake_assessment_repository() -> FakeAssessmentRepository:
    return FakeAssessmentRepository()


client = TestClient(app)


def setup_module() -> None:
    app.dependency_overrides[service_dependency] = fake_service
    app.dependency_overrides[feature_provider_dependency] = fake_feature_provider
    app.dependency_overrides[assessment_repository_dependency] = fake_assessment_repository


def teardown_module() -> None:
    app.dependency_overrides.clear()


def test_model_information() -> None:
    response = client.get("/api/v1/landslide/model")
    assert response.status_code == 200
    assert response.json()["model"]["version"] == "test"
    assert response.json()["production_ready"] is False


def test_landslide_prediction_contract() -> None:
    response = client.post(
        "/api/v1/landslide/predict",
        json={"latitude": 6.95, "longitude": 80.78, "features": FEATURES},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["component"] == "landslide"
    assert body["calibrated_probability"] == 0.3
    assert body["risk_detected"] is True
    assert body["model"] == {"name": "test-landslide", "version": "test"}


def test_rejects_missing_or_extra_features() -> None:
    incomplete = dict(FEATURES)
    incomplete.pop("soil_ph_0_30")
    response = client.post(
        "/api/v1/landslide/predict",
        json={"latitude": 6.95, "longitude": 80.78, "features": incomplete},
    )
    assert response.status_code == 422

    extra = {**FEATURES, "failure_group": "cutting"}
    response = client.post(
        "/api/v1/landslide/predict",
        json={"latitude": 6.95, "longitude": 80.78, "features": extra},
    )
    assert response.status_code == 422


def test_rejects_invalid_coordinates_and_non_finite_values() -> None:
    response = client.post(
        "/api/v1/landslide/predict",
        json={"latitude": 100, "longitude": 80.78, "features": FEATURES},
    )
    assert response.status_code == 422


def test_landslide_explanation_contract() -> None:
    response = client.post(
        "/api/v1/landslide/explain",
        json={"latitude": 6.95, "longitude": 80.78, "features": FEATURES},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["explanation_scope"] == "environmental_soil_only"
    assert body["factor_attribution"]["human_induced_absolute_share"] == 0
    assert body["factors"][0]["direction"] == "increased_risk"


def test_location_date_assessment_contract() -> None:
    response = client.post(
        "/api/v1/landslide/assess",
        json={
            "latitude": 7.157049,
            "longitude": 80.740329,
            "assessment_date": "2019-11-29",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["assessment_date"] == "2019-11-29"
    assert body["generated_features"]["road_nearest_m"] == 80.0
    assert body["feature_sources"]["rainfall"] == "test"
    assert body["feature_warnings"] == ["test proxy warning"]
    assert body["assessment_id"] == "11111111-1111-1111-1111-111111111111"
    assert body["prediction_id"] == "22222222-2222-2222-2222-222222222222"
