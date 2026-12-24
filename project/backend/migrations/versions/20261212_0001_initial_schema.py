"""Create the initial IDMERS spatial and audit schema.

Revision ID: 20261212_0001
Revises: None
"""

from alembic import op
from geoalchemy2 import Geometry
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20261212_0001"
down_revision = None
branch_labels = None
depends_on = None

UUID = sa.Uuid()
JSONB = postgresql.JSONB(astext_type=sa.Text())


def timestamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")

    op.create_table(
        "administrative_areas",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("area_type", sa.String(40), nullable=False),
        sa.Column("parent_id", UUID, sa.ForeignKey("administrative_areas.id", ondelete="SET NULL")),
        sa.Column("source", sa.String(200)),
        sa.Column("geometry", Geometry("MULTIPOLYGON", srid=4326, spatial_index=False), nullable=False),
        *timestamps(),
    )
    op.create_index("ix_administrative_areas_name", "administrative_areas", ["name"])
    op.create_index("ix_administrative_areas_area_type", "administrative_areas", ["area_type"])
    op.create_index("ix_administrative_areas_geometry", "administrative_areas", ["geometry"], postgresql_using="gist")

    op.create_table(
        "assessment_locations",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("administrative_area_id", UUID, sa.ForeignKey("administrative_areas.id", ondelete="SET NULL")),
        sa.Column("latitude", sa.Float(), nullable=False),
        sa.Column("longitude", sa.Float(), nullable=False),
        sa.Column("elevation_m", sa.Float()),
        sa.Column("geometry", Geometry("POINT", srid=4326, spatial_index=False), nullable=False),
        *timestamps(),
    )
    op.create_index("ix_assessment_locations_administrative_area_id", "assessment_locations", ["administrative_area_id"])
    op.create_index("ix_assessment_locations_geometry", "assessment_locations", ["geometry"], postgresql_using="gist")

    op.create_table(
        "risk_assessments",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("location_id", UUID, sa.ForeignKey("assessment_locations.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("status", sa.String(30), server_default="pending", nullable=False),
        sa.Column("requested_by", UUID),
        sa.Column("assessment_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("overall_risk_score", sa.Float()),
        sa.Column("risk_level", sa.String(30)),
        sa.Column("confidence", sa.Float()),
        sa.Column("explanation", JSONB),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        *timestamps(),
    )
    for column in ("location_id", "status", "requested_by", "risk_level"):
        op.create_index(f"ix_risk_assessments_{column}", "risk_assessments", [column])

    op.create_table(
        "component_predictions",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("assessment_id", UUID, sa.ForeignKey("risk_assessments.id", ondelete="CASCADE"), nullable=False),
        sa.Column("component", sa.String(50), nullable=False),
        sa.Column("model_name", sa.String(200), nullable=False),
        sa.Column("model_version", sa.String(50), nullable=False),
        sa.Column("raw_probability", sa.Float()),
        sa.Column("calibrated_probability", sa.Float()),
        sa.Column("threshold", sa.Float()),
        sa.Column("decision", sa.Boolean()),
        sa.Column("input_snapshot", JSONB, nullable=False),
        sa.Column("explanation", JSONB),
        *timestamps(),
    )
    op.create_index("ix_component_predictions_assessment_id", "component_predictions", ["assessment_id"])
    op.create_index("ix_component_prediction_lookup", "component_predictions", ["assessment_id", "component"])

    soil_columns = [
        sa.Column(name, sa.Float(), nullable=False)
        for name in (
            "soil_clay_0_30", "soil_sand_0_30", "soil_silt_0_30", "soil_oc_0_30",
            "soil_ph_0_30", "soil_bd_0_30", "soil_awc_0_30", "soil_clay_gradient",
            "soil_cec_0_30", "soil_clay_60_100",
        )
    ]
    op.create_table(
        "soil_features",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("location_id", UUID, sa.ForeignKey("assessment_locations.id", ondelete="CASCADE"), nullable=False),
        *soil_columns,
        sa.Column("source", sa.String(200), nullable=False),
        sa.Column("source_date", sa.DateTime(timezone=True)),
        sa.Column("geometry", Geometry("POINT", srid=4326, spatial_index=False), nullable=False),
        *timestamps(),
    )
    op.create_index("ix_soil_features_location_id", "soil_features", ["location_id"])
    op.create_index("ix_soil_features_geometry", "soil_features", ["geometry"], postgresql_using="gist")

    op.create_table(
        "rainfall_observations",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("station_or_grid_id", sa.String(100), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("rainfall_mm", sa.Float(), nullable=False),
        sa.Column("source", sa.String(100), nullable=False),
        sa.Column("quality_status", sa.String(30), server_default="unverified", nullable=False),
        sa.Column("geometry", Geometry("POINT", srid=4326, spatial_index=False), nullable=False),
        *timestamps(),
    )
    op.create_index("ix_rainfall_source_time", "rainfall_observations", ["station_or_grid_id", "observed_at"])
    op.create_index("ix_rainfall_observations_geometry", "rainfall_observations", ["geometry"], postgresql_using="gist")

    op.create_table(
        "model_versions",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("component", sa.String(50), nullable=False),
        sa.Column("model_name", sa.String(200), nullable=False),
        sa.Column("version", sa.String(50), nullable=False),
        sa.Column("artifact_uri", sa.Text(), nullable=False),
        sa.Column("artifact_sha256", sa.String(64), nullable=False),
        sa.Column("feature_schema", JSONB, nullable=False),
        sa.Column("metrics", JSONB, nullable=False),
        sa.Column("status", sa.String(30), server_default="candidate", nullable=False),
        sa.Column("approved_by", UUID),
        sa.Column("approved_at", sa.DateTime(timezone=True)),
        *timestamps(),
    )
    op.create_index("ix_model_versions_status", "model_versions", ["status"])
    op.create_index("uq_model_component_name_version", "model_versions", ["component", "model_name", "version"], unique=True)

    op.create_table(
        "alerts",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("assessment_id", UUID, sa.ForeignKey("risk_assessments.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("alert_level", sa.String(30), nullable=False),
        sa.Column("status", sa.String(30), server_default="draft", nullable=False),
        sa.Column("decision_reason", JSONB, nullable=False),
        sa.Column("threshold_configuration", JSONB, nullable=False),
        sa.Column("approved_by", UUID),
        sa.Column("approved_at", sa.DateTime(timezone=True)),
        *timestamps(),
    )
    for column in ("assessment_id", "alert_level", "status"):
        op.create_index(f"ix_alerts_{column}", "alerts", [column])

    op.create_table(
        "alert_deliveries",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("alert_id", UUID, sa.ForeignKey("alerts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("channel", sa.String(30), nullable=False),
        sa.Column("recipient_group", sa.String(200), nullable=False),
        sa.Column("language", sa.String(10), nullable=False),
        sa.Column("delivery_status", sa.String(30), server_default="pending", nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True)),
        sa.Column("failure_reason", sa.Text()),
        *timestamps(),
    )
    op.create_index("ix_alert_deliveries_alert_id", "alert_deliveries", ["alert_id"])
    op.create_index("ix_alert_deliveries_delivery_status", "alert_deliveries", ["delivery_status"])

    op.create_table(
        "audit_logs",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("actor_id", UUID),
        sa.Column("action", sa.String(100), nullable=False),
        sa.Column("entity_type", sa.String(100), nullable=False),
        sa.Column("entity_id", UUID),
        sa.Column("request_id", sa.String(100)),
        sa.Column("old_values", JSONB),
        sa.Column("new_values", JSONB),
        sa.Column("ip_address", sa.String(45)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    for column in ("actor_id", "action", "entity_type", "entity_id", "request_id", "created_at"):
        op.create_index(f"ix_audit_logs_{column}", "audit_logs", [column])


def downgrade() -> None:
    for table in (
        "audit_logs", "alert_deliveries", "alerts", "model_versions",
        "rainfall_observations", "soil_features", "component_predictions",
        "risk_assessments", "assessment_locations", "administrative_areas",
    ):
        op.drop_table(table)
