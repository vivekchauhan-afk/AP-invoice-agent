import { useEffect, useRef, useState } from "react";
import { CheckCircle2, FlaskConical, Loader2, Play, XCircle } from "lucide-react";
import { api } from "../api.js";
import { ms } from "../format.js";
import { Card, Chip, DecisionChip, Empty, ReasonChips } from "../components/UI.jsx";

export default function EvalPage({ notify }) {
  const [data, setData] = useState(null);
  const timer = useRef(null);

  const load = () => api.evalGet().then((d) => {
    setData(d);
    clearTimeout(timer.current);
    if (d.state.status === "running") timer.current = setTimeout(load, 2000);
  }).catch((e) => notify(e.message));

  useEffect(() => { load(); return () => clearTimeout(timer.current); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const start = async () => {
    try { await api.evalRun(); load(); } catch (e) { notify(e.message); }
  };

  const st = data?.state;
  const r = data?.results;
  const running = st?.status === "running";

  return (
    <div className="stack" style={{ gap: 20 }}>
      <div className="page-head">
        <div>
          <h1>Test results</h1>
          <p>Re-runs every example invoice from scratch on a separate copy of the data (your demo data is untouched). A test passes only if the outcome AND every expected reason are right.</p>
        </div>
        <button className="btn primary" onClick={start} disabled={running}>
          {running ? <Loader2 size={15} className="spin" /> : <Play size={15} />} {running ? "Running…" : "Run evaluation"}
        </button>
      </div>

      {running && (
        <div className="callout info">
          <div className="callout-title"><Loader2 size={14} className="spin" /> Case {st.progress} of {st.total}: {st.current}</div>
          Tests are spaced ~15 seconds apart so the free AI tier isn't overloaded.
        </div>
      )}
      {st?.status === "error" && <div className="callout danger">{st.error}</div>}

      {!r ? (
        <div className="card"><Empty icon={FlaskConical} title="No evaluation yet">Click “Run evaluation” — it takes about 3 minutes.</Empty></div>
      ) : (
        <>
          <div className="kpis">
            <div className="card kpi"><div className="label">Tests passed</div><div className="value" style={{ color: r.full_accuracy === 100 ? "var(--success)" : "var(--warning)" }}>{r.passed}/{r.total}</div><div className="hint">{r.full_accuracy}%</div></div>
            <div className="card kpi"><div className="label">Correct outcomes</div><div className="value">{r.decision_accuracy}%</div></div>
            <div className="card kpi"><div className="label">Duration</div><div className="value">{r.duration_s}s</div><div className="hint">incl. rate-limit pacing</div></div>
            <div className="card kpi"><div className="label">Last run</div><div className="value" style={{ fontSize: 16 }}>{r.run_at}</div></div>
          </div>
          <Card title="Cases" pad={false}>
            <div className="table-wrap">
              <table className="table">
                <thead><tr><th></th><th>Test</th><th>Expected</th><th>Got</th><th>Reasons</th><th>AI models</th><th className="num">Time</th></tr></thead>
                <tbody>
                  {r.cases.map((c, i) => (
                    <tr key={i}>
                      <td>{c.passed ? <CheckCircle2 size={18} style={{ color: "var(--success)" }} /> : <XCircle size={18} style={{ color: "var(--danger)" }} />}</td>
                      <td><div style={{ fontWeight: 600 }}>{c.name}</div><div className="small muted">{c.badge} · <span className="mono">{c.file}</span></div></td>
                      <td><DecisionChip code={c.expected} /></td>
                      <td>{c.actual === "ERROR" ? <Chip tone="danger">error</Chip> : <DecisionChip code={c.actual} />}</td>
                      <td className="small">
                        <ReasonChips codes={c.reason_codes} />
                        {c.missing_reasons?.length > 0 && <div style={{ color: "var(--danger)" }}>missing: {c.missing_reasons.join(", ")}</div>}
                      </td>
                      <td className="small mono">{(c.models || []).map((m) => m.replace("openai/", "")).join(", ")}</td>
                      <td className="num small">{ms(c.latency_ms)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        </>
      )}
    </div>
  );
}
