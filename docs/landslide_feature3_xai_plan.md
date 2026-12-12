# Landslide Feature 3: Individual Factor Attribution

## Research objective

For each assessed location, explain how model inputs contribute to the prediction and summarize
those contributions into environmental and human-induced groups. This is **model attribution**, not
proof of physical causality. The report and UI must not describe SHAP or LIME values as causal
effects.

## Current implementation status

The packaged model `idmers_landslide_soil_lightgbm:1.0.0` predicts from ten soil properties. It can
support soil-feature attribution, but it cannot yet compare environmental and human-induced
contributions because it has no human-factor inputs. Rainfall and terrain pipelines exist, but those
features were excluded from version 1.0.0 after spatial validation did not show a reliable overall
improvement.

## Data audit performed on 2026-12-12

### Available pre-event environmental inputs

| Group | Available variables | Status |
|---|---|---|
| Soil | 10 surface/deep soil properties | Usable |
| Terrain | elevation, slope, encoded aspect | Usable |
| Rainfall | 1, 3, 7, 14 and 30-day windows and intensity summaries | Usable with event-specific cutoff |

### Available fields that must not be prediction inputs

| Field/source | Reason for exclusion |
|---|---|
| `label` | Prediction target |
| `failure_group` | Known incident subtype; unavailable before an unknown event |
| `Inc_Type` / `Type_Code` | Incident classification recorded after observation |
| Incident `Cause` | Post-event assessment and 88.9% missing |
| `Dithawa_Inspections.Disast_Nat` | Inspection/outcome description |
| Damage and risk inspection fields | Measured after or because of a suspected event |
| `source` | Sampling process; separates positives and synthetic controls |
| `bench_lhmp_class` | Existing hazard-map output; risks circular validation and target leakage |

`norwood_km` is distance to a rainfall reference station, not distance to a road or road cutting.

### Human-factor data status after OSM acquisition

Sanitized historical OSM road and drainage geometries are now available locally, and temporal
proximity/density features have been built for all 882 samples using geometry valid on each
reference date. They are proxy variables only. A verified road-cut inventory, historical
land-cover-change layer, and time-stamped drainage-blockage inspections remain unavailable.
Therefore, the expanded data can support experimental road/drainage model attribution, but it
still cannot support an honest claim of measured road-cut, deforestation, or blockage causality.

The coverage audit found mapped roads within 500 m for 98.6% of positive samples versus 69.3% of
negative samples, a difference of 29.4 percentage points. Drainage coverage differed by 15.6
percentage points. This may represent real exposure or sample-selection/mapping bias. Model
comparison must therefore include a human-only diagnostic, retain spatial folds, report fold
variation, and reject apparent gains that do not generalize spatially.

### Fixed-fold screening result (2026-12-12)

The environmental-plus-human LightGBM candidate achieved OOF PR-AUC 0.5368, ROC-AUC 0.8387 and
Brier score 0.1285, compared with 0.3703, 0.7405 and 0.1594 for the environmental LightGBM
baseline. It improved all three metrics in all five spatial folds. In 2,000 paired spatial-block
bootstrap resamples, the PR-AUC difference was +0.1665 (95% interval +0.0932 to +0.2271), the
ROC-AUC difference was +0.0982 (+0.0466 to +0.1440), and the Brier difference was -0.0310
(-0.0547 to -0.0097).

The human-only logistic diagnostic also reached PR-AUC 0.3553 and ROC-AUC 0.7766. This confirms
that human proxies carry a strong location/sampling signal and prevents interpreting the screening
gain as causal evidence. Because the candidate was selected using these same outer folds, the next
gate is nested spatial validation; no expanded production model should be packaged yet.

### Nested validation and explanation status (2026-12-12)

Nested spatial validation confirmed the environmental-plus-human LightGBM candidate: PR-AUC
0.5267, ROC-AUC 0.8391 and Brier score 0.1075, versus 0.3753, 0.7433 and 0.1425 for the nested
environmental baseline. A second 2,000-resample paired spatial-block bootstrap estimated a PR-AUC
difference of +0.1514 (95% interval +0.0600 to +0.2346), ROC-AUC +0.0958 (+0.0479 to +0.1384),
and Brier -0.0350 (-0.0595 to -0.0134).

Research model version 2.0.0 is packaged with 22 environmental inputs and six OSM road/drainage
proxies. Grouped TreeSHAP additivity has been verified. Each explanation preserves signed feature
values and reports absolute shares for environmental soil, terrain and rainfall plus human-related
road and drainage proxy groups. The API must retain the warning that these are model-attribution
shares, not percentages of physical causation.

## Required human-factor datasets

Every dataset must include provenance, acquisition date, coordinate reference system and a time
reference that precedes the prediction/event date.

### Road and cutting indicators

- Road centerlines with road type and construction status
- Verified cutting locations or cutting segments, if available from NBRO/RDA/local authorities
- Candidate features: distance to road, road density within 250/500 m, distance to verified cut,
  cutting density and upslope/downslope relation

Distance to a road is only a proxy for human modification; it must not be presented as proof of a
road cut.

### Deforestation and land-cover indicators

- Historical land-cover rasters for dates before each event/reference date
- Candidate features: forest cover within 100/250/500 m, forest loss during the previous 1–3
  years, vegetation-change trend and bare-ground fraction

A single present-day land-cover map cannot validly represent conditions before historical events.

### Drainage indicators

- Streams, engineered drains and culverts
- Time-stamped blockage/maintenance inspections where available
- Candidate features: distance to stream/drain, drainage density, upslope contributing area and a
  pre-existing blockage indicator

Mapped waterways alone do not establish drainage blockage.

## Minimum model-ready feature groups

```text
environmental
  soil
    soil_clay_0_30 ... soil_clay_60_100
  terrain
    elevation_m, slope_deg, terrain_flat, aspect_sin, aspect_cos
  rainfall
    rain_1d_mm ... rainfall_days_7d

human_induced
  roads_and_cuttings
    distance_to_road_m, road_density_500m, distance_to_verified_cut_m
  land_cover_change
    forest_cover_250m, forest_loss_3y_250m, bare_ground_250m
  drainage
    distance_to_drain_m, drainage_density_500m, blockage_preexisting
```

Unavailable values must not be silently replaced with zero. Each feature needs an explicit missing
data strategy and a data-quality flag.

## Validation design

1. Build features using only information available before each record's reference date.
2. Keep the existing spatial blocks and outer-fold isolation.
3. Compare environmental-only and environmental-plus-human models using nested spatial CV.
4. Report PR-AUC, ROC-AUC, Brier score, recall, precision and spatial-fold variation.
5. Reject the expanded model if it only improves random or non-spatial validation.
6. Perform subgroup error analysis for natural and cutting incidents, without using subtype as an
   inference feature.
7. Run paired spatial-block bootstrap intervals before claiming improvement.

## Explanation design

Use TreeSHAP for the selected tree model. Preserve signed SHAP values in model-output space and
compute group summaries from the same values.

For one prediction, return:

- model baseline output;
- raw and calibrated probability;
- signed contribution for every feature;
- direction (`increased_risk` or `decreased_risk`);
- environmental and human-induced signed totals;
- normalized absolute contribution shares for visualization;
- feature values, units, provenance and quality flags;
- model/version and explanation-method version.

Normalized shares describe the distribution of absolute model attribution. They must not be
interpreted as percentages of physical causation.

## API target

```json
{
  "model": {"name": "...", "version": "..."},
  "calibrated_probability": 0.73,
  "factor_attribution": {
    "environmental_absolute_share": 0.68,
    "human_induced_absolute_share": 0.32
  },
  "top_factors": [
    {
      "feature": "rain_7d_mm",
      "group": "environmental.rainfall",
      "value": 142.0,
      "shap_value": 0.21,
      "direction": "increased_risk"
    }
  ],
  "warning": "Model attribution is not proof of causality."
}
```

## Implementation sequence

1. Add soil-only TreeSHAP to model version 1.0.0 as an honest interim explanation.
2. Acquire and document valid road/cutting, historical land-cover and drainage data.
3. Build leakage-safe spatial and temporal human-factor features.
4. Train and validate environmental-only versus combined candidates.
5. Package the selected expanded model with a factor-group schema.
6. Add `/api/v1/landslide/explain` and persist explanation/audit payloads.
7. Add frontend waterfall and environmental-versus-human group charts.

Feature 3 is complete only after steps 2–7 are supported by valid data and spatial validation.
