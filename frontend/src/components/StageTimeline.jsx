import { AlertTriangle, Check, Circle, Loader2, Minus, X } from "lucide-react";
import { ms } from "../format.js";

const ICONS = { passed: Check, warning: AlertTriangle, failed: X, running: Loader2, skipped: Minus };

/** Vertical stage timeline — every stage, its live status, duration and one-line outcome. */
export default function StageTimeline({ defs, stages, selected, onSelect }) {
  return (
    <nav className="card timeline" aria-label="Pipeline stages">
      {defs.map((d) => {
        const ev = stages[d.key];
        const status = ev?.status || "pending";
        const Icon = ICONS[status] || Circle;
        return (
          <button
            key={d.key}
            className={`tl-item ${status === "pending" ? "pending" : ""} ${selected === d.key ? "selected" : ""} done-${status}`}
            onClick={() => ev && onSelect(d.key)}
            disabled={!ev}
            style={{ cursor: ev ? "pointer" : "default" }}
          >
            <span className={`tl-icon ${status}`}>
              <Icon size={14} className={status === "running" ? "spin" : ""} strokeWidth={2.5} />
            </span>
            <span style={{ minWidth: 0 }}>
              <span className="tl-title">
                <span className="faint" style={{ fontVariantNumeric: "tabular-nums" }}>{d.index}.</span> {d.title}
                {ev?.duration_ms != null && status !== "running" && <span className="ms">{ms(ev.duration_ms)}</span>}
              </span>
              {ev?.summary && <span className="tl-sum">{ev.summary}</span>}
            </span>
          </button>
        );
      })}
    </nav>
  );
}
