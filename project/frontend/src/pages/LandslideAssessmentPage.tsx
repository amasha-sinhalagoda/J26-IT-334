import { FormEvent, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { BASEMAP_STYLE } from "../config/map";
import { createLandslideAssessment } from "../services/landslide-assessment";
import type { AssessmentFactor, LandslideAssessment } from "../types/assessment";
const MIN_DATE = "2015-07-08";
const MAX_DATE = "2024-07-02";
const GROUP_NAMES: Record<string, string> = {
  "environmental.soil": "Soil",
  "environmental.terrain": "Terrain",
  "environmental.rainfall": "Rainfall",
  "human_induced.road_proxies": "Road activity proxy",
  "human_induced.drainage_proxies": "Drainage proxy",
};

function prettify(value: string) {
  return value.replace(/_/g, " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function SitePicker({ latitude, longitude, onChange }: { latitude: number; longitude: number; onChange: (latitude: number, longitude: number) => void }) {
  const container = useRef<HTMLDivElement>(null);
  const map = useRef<maplibregl.Map | null>(null);
  const marker = useRef<maplibregl.Marker | null>(null);
  const onChangeRef = useRef(onChange);
  onChangeRef.current = onChange;

  useEffect(() => {
    if (!container.current) return;
    const instance = new maplibregl.Map({ container: container.current, style: BASEMAP_STYLE, center: [longitude, latitude], zoom: 10 });
    instance.addControl(new maplibregl.NavigationControl(), "bottom-right");
    marker.current = new maplibregl.Marker({ color: "#ff8b5c" }).setLngLat([longitude, latitude]).addTo(instance);
    instance.on("click", ({ lngLat }) => onChangeRef.current(Number(lngLat.lat.toFixed(6)), Number(lngLat.lng.toFixed(6))));
    map.current = instance;
    return () => { instance.remove(); map.current = null; marker.current = null; };
  }, []);

  useEffect(() => {
    marker.current?.setLngLat([longitude, latitude]);
  }, [latitude, longitude]);

  return <div ref={container} className="assessment-map" aria-label="Select a landslide assessment location on the map" />;
}

function FactorBars({ factors }: { factors: AssessmentFactor[] }) {
  const top = [...factors].sort((a, b) => Math.abs(b.shap_value) - Math.abs(a.shap_value)).slice(0, 10);
  const maximum = Math.max(...top.map((factor) => Math.abs(factor.shap_value)), 0.001);
  return <div className="factor-list">{top.map((factor) => {
    const increasing = factor.shap_value > 0;
    return <article className="factor-row" key={factor.feature}>
      <div className="factor-heading"><span>{prettify(factor.feature)}</span><small>{GROUP_NAMES[factor.group] ?? factor.group}</small><b className={increasing ? "risk-up" : "risk-down"}>{increasing ? "+" : ""}{factor.shap_value.toFixed(3)}</b></div>
      <div className="factor-track"><i className={increasing ? "risk-up-bg" : "risk-down-bg"} style={{ width: `${Math.max(3, Math.abs(factor.shap_value) / maximum * 100)}%` }} /></div>
      <div className="factor-meta"><span>Observed value: {factor.value.toLocaleString(undefined, { maximumFractionDigits: 2 })}</span><span>{(factor.absolute_share * 100).toFixed(1)}% of explanation</span></div>
    </article>;
  })}</div>;
}

export default function LandslideAssessmentPage() {
  const [latitude, setLatitude] = useState(7.157049);
  const [longitude, setLongitude] = useState(80.740329);
  const [date, setDate] = useState("2019-11-29");
  const [result, setResult] = useState<LandslideAssessment | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const groupRows = useMemo(() => {
    if (!result) return [];
    const groups = new Map<string, number>();
    result.factors.forEach((factor) => groups.set(factor.group, (groups.get(factor.group) ?? 0) + factor.absolute_share));
    return [...groups.entries()].sort((a, b) => b[1] - a[1]);
  }, [result]);

  async function assess(event: FormEvent) {
    event.preventDefault();
    setLoading(true); setError(null);
    try {
      setResult(await createLandslideAssessment({ latitude, longitude, assessment_date: date }));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Assessment failed.");
    } finally { setLoading(false); }
  }

  const probability = result ? result.calibrated_probability * 100 : 0;
  const environmental = result ? result.factor_attribution.environmental_absolute_share * 100 : 0;
  const human = result ? result.factor_attribution.human_induced_absolute_share * 100 : 0;

  return <main className="assessment-page">
    <header className="assessment-header">
      <Link to="/" className="assessment-brand"><span>IDMERS / COMPONENT 02</span><strong>Landslide Intelligence</strong></Link>
      <nav><Link to="/map">Risk map</Link><a href="http://localhost:8000/docs" target="_blank" rel="noreferrer">API docs ↗</a></nav>
    </header>

    <section className="assessment-intro">
      <div><p className="assessment-overline">SITE-LEVEL DECISION SUPPORT</p><h1>Explain what drives<br /><em>landslide risk.</em></h1></div>
      <p>Select a location and historical assessment date. The service derives soil, terrain, rainfall, road and drainage features, then explains the individual prediction.</p>
    </section>

    <div className="assessment-workspace">
      <section className="assessment-input-panel">
        <div className="assessment-section-title"><span>01</span><div><h2>Choose a site</h2><p>Click the map or enter coordinates.</p></div></div>
        <SitePicker latitude={latitude} longitude={longitude} onChange={(lat, lng) => { setLatitude(lat); setLongitude(lng); }} />
        <form onSubmit={assess} className="assessment-form">
          <div className="coordinate-fields"><label>Latitude<input required type="number" min="5" max="10" step="0.000001" value={latitude} onChange={(e) => setLatitude(Number(e.target.value))} /></label><label>Longitude<input required type="number" min="79" max="82" step="0.000001" value={longitude} onChange={(e) => setLongitude(Number(e.target.value))} /></label></div>
          <label>Assessment date<input required type="date" min={MIN_DATE} max={MAX_DATE} value={date} onChange={(e) => setDate(e.target.value)} /></label>
          <small>Available feature history: {MIN_DATE} to {MAX_DATE}</small>
          <button type="submit" disabled={loading}>{loading ? "Building assessment…" : "Run landslide assessment"}<span>→</span></button>
        </form>
        {error && <div className="assessment-error" role="alert"><strong>Assessment unavailable</strong><span>{error}</span></div>}
      </section>

      <section className="assessment-results" aria-live="polite">
        {!result && !loading && <div className="assessment-empty"><span>02</span><div className="empty-rings"><i /><i /><b>?</b></div><h2>Results will appear here</h2><p>Run an assessment to see probability, factor attribution and site-specific explanation.</p></div>}
        {loading && <div className="assessment-empty"><span>02</span><div className="assessment-spinner" /><h2>Deriving site features</h2><p>Reading spatial and historical sources, then calculating SHAP contributions.</p></div>}
        {result && !loading && <>
          <div className="result-heading"><div><p>02 / ASSESSMENT RESULT</p><h2>{result.risk_detected ? "Elevated signal detected" : "Below development threshold"}</h2><span>{result.latitude.toFixed(5)}° N, {result.longitude.toFixed(5)}° E · {result.assessment_date}</span></div><span className={`risk-status ${result.risk_detected ? "detected" : "not-detected"}`}>{result.risk_detected ? "REVIEW" : "MONITOR"}</span></div>
          <div className="probability-card"><div><span>Calibrated probability</span><strong>{probability.toFixed(1)}<small>%</small></strong><p>Model threshold: {(result.development_threshold * 100).toFixed(1)}%</p></div><div className="probability-gauge" style={{ "--probability": `${probability * 3.6}deg` } as React.CSSProperties}><b>{probability.toFixed(0)}%</b></div></div>
          <div className="attribution-card"><div className="result-subheading"><span>03</span><div><h3>What contributes to this result?</h3><p>Relative share of the local model explanation, not proof of causality.</p></div></div><div className="attribution-split"><div className="attribution-donut" style={{ "--environmental": `${environmental * 3.6}deg` } as React.CSSProperties}><span><b>{environmental.toFixed(0)}%</b>environmental</span></div><div className="attribution-legend"><div><i className="environmental-dot"/><span>Environmental factors<small>Soil, terrain and rainfall</small></span><b>{environmental.toFixed(1)}%</b></div><div><i className="human-dot"/><span>Human-activity proxies<small>Mapped roads and drainage</small></span><b>{human.toFixed(1)}%</b></div></div></div>
            <div className="group-bars">{groupRows.map(([group, share]) => <div key={group}><span>{GROUP_NAMES[group] ?? group}</span><i><b style={{ width: `${share * 100}%` }}/></i><strong>{(share * 100).toFixed(1)}%</strong></div>)}</div>
          </div>
          <div className="factors-card"><div className="result-subheading"><span>04</span><div><h3>Strongest site-level factors</h3><p>SHAP values show whether each feature pushed model risk up or down.</p></div></div><div className="factor-key"><span><i className="risk-up-bg"/> Increased risk</span><span><i className="risk-down-bg"/> Decreased risk</span></div><FactorBars factors={result.factors} /></div>
          {(result.warnings.length > 0 || result.feature_warnings.length > 0 || result.out_of_range_features.length > 0) && <div className="result-warning"><strong>Data and model notices</strong>{[...result.warnings, ...result.feature_warnings].map((warning) => <p key={warning}>{warning}</p>)}{result.out_of_range_features.length > 0 && <p>Outside training range: {result.out_of_range_features.join(", ")}</p>}</div>}
          <details className="trace-card"><summary>Assessment traceability</summary><dl><div><dt>Model</dt><dd>{result.model.name} v{result.model.version}</dd></div><div><dt>Method</dt><dd>{result.explanation_method}</dd></div><div><dt>Request ID</dt><dd>{result.request_id}</dd></div><div><dt>Assessment ID</dt><dd>{result.assessment_id}</dd></div><div><dt>Prediction ID</dt><dd>{result.prediction_id}</dd></div></dl></details>
        </>}
      </section>
    </div>
    <footer className="assessment-footer"><span>Research prototype · Not an official warning system</span><span>Human-factor layers are historical mapping proxies, not direct observations of road cutting or blocked drainage.</span></footer>
  </main>;
}
