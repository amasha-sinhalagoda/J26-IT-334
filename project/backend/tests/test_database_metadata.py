from app.db.base import Base
import app.db.models  # noqa: F401


def test_initial_database_tables_are_registered() -> None:
    assert set(Base.metadata.tables) == {
        "administrative_areas",
        "assessment_locations",
        "risk_assessments",
        "component_predictions",
        "soil_features",
        "rainfall_observations",
        "model_versions",
        "alerts",
        "alert_deliveries",
        "audit_logs",
    }


def test_spatial_columns_use_wgs84() -> None:
    for table_name in (
        "administrative_areas",
        "assessment_locations",
        "soil_features",
        "rainfall_observations",
    ):
        geometry = Base.metadata.tables[table_name].c.geometry.type
        assert geometry.srid == 4326
