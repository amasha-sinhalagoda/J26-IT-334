export type AssessmentFactor = {
  feature: string;
  group: string;
  value: number;
  shap_value: number;
  absolute_share: number;
  direction: "increased_risk" | "decreased_risk" | "neutral";
};

export type LandslideAssessment = {
  request_id: string;
  assessment_id: string;
  prediction_id: string;
  model: { name: string; version: string };
  latitude: number;
  longitude: number;
  assessment_date: string;
  raw_probability: number;
  calibrated_probability: number;
  development_threshold: number;
  risk_detected: boolean;
  explanation_method: string;
  explanation_scope: string;
  factor_attribution: {
    environmental_signed_total: number;
    human_induced_signed_total: number;
    environmental_absolute_share: number;
    human_induced_absolute_share: number;
  };
  factors: AssessmentFactor[];
  warnings: string[];
  feature_warnings: string[];
  explanation_warning: string;
  out_of_range_features: string[];
  feature_sources: Record<string, string>;
};

export type LandslideAssessmentInput = {
  latitude: number;
  longitude: number;
  assessment_date: string;
};
