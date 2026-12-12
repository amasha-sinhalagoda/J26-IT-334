# ID-MERS Landslide Model Card

## Model

- Name: `idmers_landslide_soil_lightgbm`
- Version: `1.0.0`
- Algorithm: LightGBM binary classifier with Platt probability calibration
- Intended region: Nuwara Eliya research area, Sri Lanka
- Decision threshold: `0.137900` calibrated probability

## Intended use

Research decision support for landslide susceptibility. The model may contribute
to a wider risk-assessment pipeline but must not independently trigger public
evacuation or emergency alerts.

## Inputs

Ten static soil properties listed in `feature_schema.json`. Feature order and
units must match the training pipeline. Missing or out-of-range inputs should be
rejected or explicitly flagged by the serving API.

## Spatial cross-validation performance

- PR-AUC: `0.4653`
- ROC-AUC: `0.7882`
- Brier score, raw probabilities: `0.1372`
- Development-policy recall: `0.8027`
- Development-policy precision: `0.3305`
- Development-policy specificity: `0.6748`

## Limitations

- No independent external test dataset is currently available.
- The threshold was developed from spatial out-of-fold predictions and is not a
  production safety guarantee.
- The model uses static soil properties and does not represent real-time rainfall.
- Performance varies geographically and cutting-related failures remain a known
  concern.
- Calibration fitted to cross-validation predictions is applied to a final model
  trained on all records; monitor calibration after deployment.

## Safety and monitoring

Log model version, inputs, raw probability, calibrated probability, threshold,
and decision. Monitor input ranges, alert rate, calibration, geographic drift,
false negatives, and subgroup recall. Human review and the rule-based alert
decision engine remain required.
