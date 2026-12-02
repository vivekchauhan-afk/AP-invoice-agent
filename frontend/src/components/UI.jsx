import { AlertTriangle, CheckCircle2, Inbox, XCircle } from "lucide-react";
import { decisionMeta, reasonText } from "../format.js";
import { useTech } from "../prefs.js";

export function Chip({ tone = "", children, title, className = "" }) {
  return (
    <span className={`chip ${tone} ${className}`} title={title}>
      {children}
    </span>
  );
}

export function DecisionChip({ code, short = true }) {
  const m = decisionMeta(code);
  const Icon = m.icon;
  return (
    <Chip tone={m.tone} title={m.label}>
      <Icon size={12} /> {short ? m.short : m.label}
    </Chip>
  );
}

/** Reason codes as plain-English chips; the raw code is shown only in technical mode (always in the tooltip). */
export function ReasonChips({ codes = [], labels = {}, max = 99, tone = "" }) {
  const tech = useTech();
  if (!codes?.length) return <span className="faint small">—</span>;
  const shown = codes.slice(0, max);
  return (
    <span className="row-flex" style={{ gap: 4 }}>
      {shown.map((c) => (
        <Chip key={c} tone={tone} className={tech ? "code" : ""} title={`${labels[c] || reasonText(c)} (${c})`}>
          {tech ? c : reasonText(c)}
        </Chip>
      ))}
      {codes.length > max && <span className="faint small">+{codes.length - max} more</span>}
    </span>
  );
}

const ICON = { PASS: CheckCircle2, WARN: AlertTriangle, FAIL: XCircle };
const STATUS_WORD = { PASS: "OK", WARN: "Note", FAIL: "Problem" };

export function CheckList({ checks = [] }) {
  const tech = useTech();
  if (!checks.length) return null;
  return (
    <div className="stack" style={{ gap: 8 }}>
      {checks.map((c, i) => {
        const Icon = ICON[c.status] || CheckCircle2;
        return (
          <div key={`${c.rule_id}-${i}`} className={`check ${c.status}`}>
            <Icon size={18} className={`ico-${c.status}`} style={{ marginTop: 1 }} aria-label={STATUS_WORD[c.status]} />
            <div>
              <div className="name">
                {c.rule_name}
                {c.status !== "PASS" && <span className={`chip ${c.status === "FAIL" ? "danger" : "warning"}`}>{STATUS_WORD[c.status]}</span>}
                {tech && <span className="chip code">{c.rule_id}</span>}
              </div>
              <div className="sum">{c.summary}</div>
            </div>
          </div>
        );
      })}
    </div>
  );
}

export function KV({ items }) {
  return (
    <dl className="kv">
      {items
        .filter(Boolean)
        .map(([k, v]) => [
          <dt key={`k-${k}`}>{k}</dt>,
          <dd key={`v-${k}`}>{v === null || v === undefined || v === "" ? <span className="faint">—</span> : v}</dd>,
        ])}
    </dl>
  );
}

export function ScoreBar({ value, width = 90 }) {
  const v = Math.max(0, Math.min(1, Number(value) || 0));
  const tone = v >= 0.7 ? "good" : v >= 0.45 ? "mid" : "bad";
  return (
    <div className={`score-bar ${tone}`} style={{ width }} role="img" aria-label={`score ${v.toFixed(2)}`}>
      <div style={{ width: `${v * 100}%` }} />
    </div>
  );
}

export function Empty({ icon: Icon = Inbox, title, children }) {
  return (
    <div className="empty">
      <Icon size={32} />
      <div style={{ fontWeight: 600, color: "var(--text-2)" }}>{title}</div>
      {children && <div className="small" style={{ marginTop: 4 }}>{children}</div>}
    </div>
  );
}

export function Card({ title, sub, actions, children, pad = true, className = "" }) {
  return (
    <section className={`card ${className}`}>
      {(title || actions) && (
        <div className="card-head">
          <div>
            {title && <h2>{title}</h2>}
            {sub && <div className="sub">{sub}</div>}
          </div>
          {actions}
        </div>
      )}
      <div className={pad ? "card-pad" : ""}>{children}</div>
    </section>
  );
}
