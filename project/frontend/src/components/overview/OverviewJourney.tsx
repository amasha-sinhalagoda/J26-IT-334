import { motion, useReducedMotion } from "motion/react";
import { BrainCircuit, CheckCircle2, Database, FileWarning, MapPinned, Radar, ShieldAlert, SlidersHorizontal } from "lucide-react";
import { Link } from "react-router-dom";
import { landingContent as content } from "../../content/en";

const workflowIcons = [Database, SlidersHorizontal, Radar, BrainCircuit, MapPinned];
const boundaryIcons = [FileWarning, ShieldAlert, BrainCircuit, CheckCircle2];
const reveal = { hidden: { opacity: 0, y: 28 }, visible: { opacity: 1, y: 0 } };

export default function OverviewJourney() {
  const reduceMotion = useReducedMotion();
  const transition = { duration: reduceMotion ? 0 : .65, ease: "easeOut" as const };

  return <>
    <section className="journey-workflow" id="workflow">
      <div className="journey-workflow-overlay"/>
      <motion.header variants={reveal} initial="hidden" whileInView="visible" viewport={{ once: true, amount: .3 }} transition={transition}>
        <div className="cinematic-section-label"><span>03</span><p>OPERATING MODEL</p></div>
        <p className="cinematic-eyebrow">DATA TO DECISION</p>
        <h2>A traceable path from evidence to action.</h2>
        <p>Every stage preserves the source, model output and decision context so teams can inspect how an assessment was produced.</p>
      </motion.header>
      <div className="journey-steps">{content.workflow.map((step, index) => {
        const Icon = workflowIcons[index];
        return <motion.article key={step.number} variants={reveal} initial="hidden" whileInView="visible" viewport={{ once: true, amount: .25 }} transition={{ ...transition, delay: index * .08 }}><div><span>{step.number}</span><Icon size={18}/></div><h3>{step.title}</h3><p>{step.text}</p><i/></motion.article>;
      })}</div>
    </section>

    <section className="journey-capability">
      <div className="capability-image" aria-hidden="true"/>
      <div className="capability-content">
        <motion.header variants={reveal} initial="hidden" whileInView="visible" viewport={{ once: true, amount: .3 }} transition={transition}>
          <div className="cinematic-section-label"><span>04</span><p>CURRENT CAPABILITY</p></div>
          <p className="cinematic-eyebrow">LANDSLIDE INTELLIGENCE</p>
          <h2>Built to explain an individual site assessment.</h2>
          <p>The operational component combines environmental evidence with mapped human-activity proxies and explains how each factor influenced the result.</p>
        </motion.header>
        <div className="journey-stats">{content.capabilities.map((item, index) => <motion.article key={item.label} variants={reveal} initial="hidden" whileInView="visible" viewport={{ once: true }} transition={{ ...transition, delay: index * .08 }}><span>{String(index + 1).padStart(2, "0")}</span><strong>{item.value}</strong><h3>{item.label}</h3><p>{item.detail}</p></motion.article>)}</div>
        <motion.div className="journey-cta" variants={reveal} initial="hidden" whileInView="visible" viewport={{ once: true }} transition={{ ...transition, delay: .2 }}><div><span><i/> AVAILABLE NOW</span><h3>Run a site-level landslide assessment</h3><p>Select a location and historical date to generate probability, threshold comparison and SHAP factor attribution.</p></div><Link to="/assess">Start assessment</Link></motion.div>
      </div>
    </section>

    <section className="journey-governance" id="governance">
      <motion.header variants={reveal} initial="hidden" whileInView="visible" viewport={{ once: true, amount: .3 }} transition={transition}>
        <div className="cinematic-section-label"><span>05</span><p>RESPONSIBLE USE</p></div>
        <p className="cinematic-eyebrow">RESEARCH BOUNDARIES</p>
        <h2>Decision support, with limitations made visible.</h2>
        <p>Trust depends on showing what the system knows, what it estimates and where professional judgement remains essential.</p>
      </motion.header>
      <div className="governance-grid">{content.boundaries.map((item, index) => {
        const Icon = boundaryIcons[index];
        return <motion.article key={item} variants={reveal} initial="hidden" whileInView="visible" viewport={{ once: true, amount: .25 }} transition={{ ...transition, delay: index * .08 }}><div><Icon size={19}/><span>{String(index + 1).padStart(2, "0")}</span></div><p>{item}</p></motion.article>;
      })}</div>
      <motion.div className="governance-close" variants={reveal} initial="hidden" whileInView="visible" viewport={{ once: true }} transition={transition}><span>IDMERS / J26-IT-334</span><h3>Evidence for earlier action.<br/>Context for better decisions.</h3><div><Link to="/map">Open operations dashboard</Link><Link to="/assess">Assess a location</Link></div></motion.div>
    </section>
  </>;
}
