from fastapi.testclient import TestClient

from app.api.v1.landslide import service_dependency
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


def fake_service() -> FakeLandslideService:
    return FakeLandslideService()


client = TestClient(app)


def setup_module() -> None:
    app.dependency_overrides[service_dependency] = fake_service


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
