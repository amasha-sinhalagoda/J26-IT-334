import { motion, useReducedMotion } from "motion/react";
import { CloudRain, Database, Map, Mountain, Network, RadioTower, Route, ShieldCheck, Users, Waves } from "lucide-react";
import { Link } from "react-router-dom";

const comparison = [
  ["Separate hazard datasets", "Shared data foundation"],
  ["Broad regional information", "Location-specific assessment"],
  ["Prediction without context", "Factor-level explanation"],
  ["Disconnected response planning", "One operational picture"],
] as const;

const inputs = [
  { label: "Rainfall", icon: CloudRain },
  { label: "Soil and terrain", icon: Mountain },
  { label: "Disaster records", icon: Database },
  { label: "Roads and drainage", icon: Route },
] as const;

const outcomes = [
  { title: "Earlier awareness", text: "Location-specific evidence", icon: RadioTower },
  { title: "Clearer understanding", text: "Environmental and human factors", icon: Network },
  { title: "Shared decisions", text: "One operational picture", icon: Users },
  { title: "Coordinated response", text: "Routes, resources and alerts", icon: ShieldCheck },
] as const;

const reveal = { hidden: { opacity: 0, y: 24 }, visible: { opacity: 1, y: 0 } };

export default function ProposedSolution() {
  const reduceMotion = useReducedMotion();
  const transition = reduceMotion ? { duration: 0 } : { duration: .65, ease: "easeOut" as const };

  return <section className="solution-section" id="system">
    <motion.header className="solution-heading" variants={reveal} initial="hidden" whileInView="visible" viewport={{ once: true, amount: .35 }} transition={transition}>
      <div className="overview-section-label"><span>02</span><p>PROPOSED SOLUTION</p></div>
      <div><p className="overview-eyebrow">FROM EVIDENCE TO EARLIER ACTION</p><h2>Reducing disaster impacts starts with a clearer, connected picture.</h2><p>IDMERS is our proposed approach for bringing hazard assessment, exposed communities, decision support and emergency response into one traceable workflow.</p></div>
    </motion.header>

    <motion.div className="solution-comparison" variants={reveal} initial="hidden" whileInView="visible" viewport={{ once: true, amount: .25 }} transition={{ ...transition, delay: .1 }}>
      <div className="comparison-title"><span>Current challenge</span><span>IDMERS approach</span></div>
      {comparison.map(([problem, solution]) => <div className="comparison-row" key={problem}><p>{problem}</p><i/><strong>{solution}</strong></div>)}
    </motion.div>

    <div className="solution-architecture">
      <div className="architecture-label"><span>CONNECTED SYSTEM ARCHITECTURE</span><small>Component services exchange structured evidence through a shared contract.</small></div>
      <svg className="architecture-lines" viewBox="0 0 1200 480" preserveAspectRatio="none" aria-hidden="true">
        <motion.path d="M 215 240 C 270 240 278 135 340 135" initial={{ pathLength: 0 }} whileInView={{ pathLength: 1 }} viewport={{ once: true }} transition={{ duration: reduceMotion ? 0 : .7 }} />
        <motion.path d="M 215 240 C 270 240 278 345 340 345" initial={{ pathLength: 0 }} whileInView={{ pathLength: 1 }} viewport={{ once: true }} transition={{ duration: reduceMotion ? 0 : .7, delay: .12 }} />
        <motion.path d="M 555 135 C 610 135 610 240 665 240" initial={{ pathLength: 0 }} whileInView={{ pathLength: 1 }} viewport={{ once: true }} transition={{ duration: reduceMotion ? 0 : .7, delay: .28 }} />
        <motion.path d="M 555 345 C 610 345 610 240 665 240" initial={{ pathLength: 0 }} whileInView={{ pathLength: 1 }} viewport={{ once: true }} transition={{ duration: reduceMotion ? 0 : .7, delay: .35 }} />
        <motion.path d="M 835 240 L 900 240" initial={{ pathLength: 0 }} whileInView={{ pathLength: 1 }} viewport={{ once: true }} transition={{ duration: reduceMotion ? 0 : .55, delay: .55 }} />
        <motion.path d="M 1035 240 L 1090 240" initial={{ pathLength: 0 }} whileInView={{ pathLength: 1 }} viewport={{ once: true }} transition={{ duration: reduceMotion ? 0 : .45, delay: .7 }} />
      </svg>

      <motion.article className="architecture-node data-node" variants={reveal} initial="hidden" whileInView="visible" viewport={{ once: true }} transition={transition}>
        <div className="node-heading"><Database size={18}/><span>Shared inputs</span></div><h3>Data foundation</h3><ul>{inputs.map(({ label, icon: Icon }) => <li key={label}><Icon size={14}/>{label}</li>)}</ul>
      </motion.article>
      <motion.article className="architecture-node hazard-node landslide-node" variants={reveal} initial="hidden" whileInView="visible" viewport={{ once: true }} transition={{ ...transition, delay: .1 }}>
        <div className="node-heading"><Mountain size={18}/><span>Component 01</span></div><b className="node-ready">Available</b><h3>Landslide intelligence</h3><p>Site risk, probability and factor attribution.</p><Link to="/assess">Open assessment</Link>
      </motion.article>
      <motion.article className="architecture-node hazard-node flood-node" variants={reveal} initial="hidden" whileInView="visible" viewport={{ once: true }} transition={{ ...transition, delay: .18 }}>
        <div className="node-heading"><Waves size={18}/><span>Component 02</span></div><b className="node-progress">In development</b><h3>Flood impact</h3><p>Extent, exposed population and priority areas.</p>
      </motion.article>
      <motion.article className="architecture-node decision-node" variants={reveal} initial="hidden" whileInView="visible" viewport={{ once: true }} transition={{ ...transition, delay: .35 }}>
        <div className="node-heading"><Network size={18}/><span>Component 03</span></div><b className="node-progress">In development</b><h3>Decision support</h3><p>Aggregated evidence, priority and context.</p>
      </motion.article>
      <motion.article className="architecture-node response-node" variants={reveal} initial="hidden" whileInView="visible" viewport={{ once: true }} transition={{ ...transition, delay: .5 }}>
        <div className="node-heading"><RadioTower size={18}/><span>Component 04</span></div><b className="node-progress">In development</b><h3>Emergency response</h3><p>Resources, routes and dissemination.</p>
      </motion.article>
      <motion.article className="architecture-node output-node" variants={reveal} initial="hidden" whileInView="visible" viewport={{ once: true }} transition={{ ...transition, delay: .65 }}>
        <Map size={21}/><h3>Operational map</h3><p>One shared view</p>
      </motion.article>
    </div>

    <div className="solution-outcomes">{outcomes.map(({ title, text, icon: Icon }, index) => <motion.article key={title} variants={reveal} initial="hidden" whileInView="visible" viewport={{ once: true }} transition={{ ...transition, delay: index * .08 }}><Icon size={19}/><span>{String(index + 1).padStart(2, "0")}</span><h3>{title}</h3><p>{text}</p></motion.article>)}</div>
  </section>;
}
