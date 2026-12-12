from pathlib import Path

import numpy as np
import pandas as pd

from app.services.components.landslide_features import LandslideFeatureProvider


DATA_ROOT = (
    Path(__file__).resolve().parents[3] / "model" / "cp_landslide" / "data"
)


def test_runtime_features_reproduce_training_pipeline() -> None:
    expected = pd.read_csv(
        DATA_ROOT / "processed" / "dataset_temporal_power_terrain_human.csv"
    ).iloc[0]
    provider = LandslideFeatureProvider(DATA_ROOT)
    generated, sources, warnings = provider.build(
        float(expected["meta_lat"]),
        float(expected["meta_lon"]),
        pd.Timestamp(expected["ref_date"]).date(),
    )
    actual = generated.model_dump()

    for feature, value in actual.items():
        assert np.isclose(
            value,
            float(expected[feature]),
            rtol=1e-5,
            atol=1e-5,
        ), f"Runtime parity failed for {feature}: {value} != {expected[feature]}"
    assert set(sources) == {"soil", "terrain", "rainfall", "roads_and_drainage"}
    assert warnings
