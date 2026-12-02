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

