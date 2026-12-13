import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { landingContent as content } from "../content/en";
import ProposedSolution from "../components/overview/ProposedSolution";

function HistoricalTimeline() {
  const timeline = useRef<HTMLDivElement>(null);
  const [activeEvent, setActiveEvent] = useState(0);

  useEffect(() => {
    const root = timeline.current;
    if (!root) return;
    const updateActiveEvent = () => {
      const bounds = root.getBoundingClientRect();
      const scrollable = Math.max(root.offsetHeight - window.innerHeight, 1);
      const progress = Math.min(1, Math.max(0, -bounds.top / scrollable));
      setActiveEvent(Math.min(content.history.length - 1, Math.floor(progress * content.history.length)));
    };
    updateActiveEvent();
    window.addEventListener("scroll", updateActiveEvent, { passive: true });
    window.addEventListener("resize", updateActiveEvent);
    return () => {
      window.removeEventListener("scroll", updateActiveEvent);
      window.removeEventListener("resize", updateActiveEvent);
    };
  }, []);

  function showHistoricalEvent(index: number) {
    const root = timeline.current;
    if (!root) return;
    const start = window.scrollY + root.getBoundingClientRect().top;
    const distance = Math.max(root.offsetHeight - window.innerHeight, 1);
    window.scrollTo({ top: start + distance * (index / Math.max(content.history.length - 1, 1)), behavior: "smooth" });
  }

  return <section className="cinema-history" id="history">
    <header className="cinema-intro"><span>01 / WHY THIS SYSTEM</span><h2>Disasters leave a record.<br />The pattern demands a response.</h2><p>Four moments in Sri Lanka's recent history show why hazard evidence, local impact and emergency decisions must be understood together.</p></header>
    <div className="compact-history-scroll" ref={timeline}>
      <div className="compact-visual" aria-hidden="true">
        {content.history.map((event, index) => <div className={`compact-image ${activeEvent === index ? "active" : ""}`} key={event.year} style={{ backgroundImage: `linear-gradient(90deg, rgba(3,14,19,.38), rgba(3,14,19,.08)), url('${event.image}')` }}/>) }
        <span className="compact-year">{content.history[activeEvent].year}</span>
        <div className="compact-visual-label"><i/><span>Historical incident</span></div>
        <div className="compact-photo-caption" key={content.history[activeEvent].year}>
          <div><span>{String(activeEvent + 1).padStart(2, "0")} / 04</span><strong>{content.history[activeEvent].year}</strong></div>
          <i/>
          <div><b>{content.history[activeEvent].title}</b><small>{content.history[activeEvent].type}</small></div>
        </div>
      </div>
      <nav className="compact-progress" aria-label="Historical chapters">{content.history.map((event, index) => <button className={activeEvent === index ? "active" : ""} type="button" onClick={() => showHistoricalEvent(index)} key={event.year}><i/><span>{String(index + 1).padStart(2, "0")}</span><b>{event.year}</b></button>)}</nav>
    </div>
  </section>;
}

export default function ResearchLandingPage() {
  return <div className="overview-page">
    <header className="overview-header">
      <Link className="overview-brand" to="/"><span className="overview-mark">ID</span><span><strong>{content.product}</strong><small>{content.fullName}</small></span></Link>
      <nav aria-label="Primary navigation"><a href="#system">System</a><a href="#workflow">Workflow</a><a href="#governance">Governance</a><Link className="overview-secondary" to="/assess">Assess a site</Link><Link className="overview-primary" to="/map">Open dashboard</Link></nav>
    </header>

    <main>
      <section className="overview-hero">
        <div className="overview-hero-copy">
          <h1>See the risk.<br />Support the <em>response.</em></h1>
          <p className="overview-summary">{content.summary}</p>
          <div className="overview-actions"><Link className="overview-primary hero-action" to="/map">Open operations dashboard</Link><Link className="overview-text-link" to="/assess">Assess a location</Link></div>
          <div className="overview-trust"><div className="trust-pulse"><i/><span><b>System online</b><small>API and spatial services</small></span></div><div><span><b>Landslide v2.0.0</b><small>Explainable site assessment</small></span></div></div>
        </div>
        <div className="overview-hero-foot"><p>From environmental evidence to coordinated decision support—bringing hazard assessment, impact context and response planning into one shared operational view.</p><div className="overview-study-areas"><div className="overview-scope"><span>Landslide study area</span><strong>{content.landslideStudyArea}</strong><small>{content.landslideDivisions}</small></div><div className="overview-scope"><span>Flood study areas</span><strong>{content.floodStudyArea}</strong><small>{content.country}</small></div></div></div>
      </section>

      <HistoricalTimeline />

      <ProposedSolution />

      <section className="overview-workflow" id="workflow"><div className="overview-section-label"><span>03</span><p>OPERATING MODEL</p></div><div className="overview-section-main"><p className="overview-eyebrow">DATA TO DECISION</p><h2>A traceable path from evidence to action.</h2><div className="workflow-line">{content.workflow.map((step) => <article key={step.number}><span>{step.number}</span><div><h3>{step.title}</h3><p>{step.text}</p></div></article>)}</div></div></section>

      <section className="overview-capabilities overview-section"><div className="overview-section-label"><span>04</span><p>CURRENT CAPABILITY</p></div><div className="overview-section-main"><p className="overview-eyebrow">LANDSLIDE COMPONENT</p><h2>Built to explain an individual site assessment.</h2><div className="capability-grid">{content.capabilities.map((item) => <article key={item.label}><strong>{item.value}</strong><span>{item.label}</span><p>{item.detail}</p></article>)}</div><div className="capability-callout"><div><span>AVAILABLE NOW</span><h3>Site-level landslide assessment</h3><p>Select a location and historical date to generate probability, threshold comparison and factor-level SHAP attribution.</p></div><Link className="overview-primary" to="/assess">Start assessment</Link></div></div></section>

      <section className="overview-governance" id="governance"><div className="overview-section-label"><span>05</span><p>RESPONSIBLE USE</p></div><div className="overview-section-main"><p className="overview-eyebrow">RESEARCH BOUNDARIES</p><h2>Decision support, with limitations made visible.</h2><ol>{content.boundaries.map((item, index) => <li key={item}><span>{String(index + 1).padStart(2, "0")}</span><p>{item}</p></li>)}</ol></div></section>
    </main>

    <footer className="overview-footer"><div><strong>{content.product}</strong><span>{content.fullName}</span></div><div><span>{content.institution}</span><span>Research prototype · {content.project}</span></div></footer>
  </div>;
}
