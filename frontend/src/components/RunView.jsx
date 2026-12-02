import { useEffect, useMemo, useState } from "react";
import { ExternalLink, FileText, Loader2, XCircle } from "lucide-react";
import { openPdf } from "../api.js";
import { friendlyError, ms } from "../format.js";
import { useTech } from "../prefs.js";
import DecisionBanner from "./DecisionBanner.jsx";
import StageDetail from "./StageDetail.jsx";
import StageTimeline from "./StageTimeline.jsx";
import { Chip } from "./UI.jsx";

function Elapsed({ startedAt, done, finalMs }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (done) return undefined;
    const t = setInterval(() => setNow(Date.now()), 100);
    return () => clearInterval(t);
  }, [done]);
  if (done && finalMs != null) return <span className="mono">{ms(finalMs)}</span>;
  if (!startedAt) return null;
  return <span className="mono">{((now - startedAt) / 1000).toFixed(1)} s</span>;
}

/**
 * Live run view: header + progress, decision banner (when done), and a 3-pane layout —
 * stage timeline (left) · selected stage detail (center) · the source document (right).
 */
export default function RunView({ run, defs, onGoReview }) {
  const tech = useTech();
  const { stages, result, error, startedAt, filename, runId, model, pdfUrl } = run;
  const [selected, setSelected] = useState(null);
  const [pinned, setPinned] = useState(false);

  // Auto-follow the active stage unless the user picked one.
  const active = useMemo(() => {
    const running = defs.find((d) => stages[d.key]?.status === "running");
    if (running) return running.key;
    const done = defs.filter((d) => stages[d.key]);
    return done.length ? done[done.length - 1].key : defs[0]?.key;
  }, [stages, defs]);
  useEffect(() => { if (!pinned) setSelected(active); }, [active, pinned]);
  useEffect(() => { setPinned(false); }, [runId]);

  const completed = defs.filter((d) => stages[d.key] && stages[d.key].status !== "running").length;
  const doc = result?.document || stages.ingest?.payload;
  const previews = doc?.page_preview_urls || [];
  const sel = selected || active;
  const def = defs.find((d) => d.key === sel);

  return (
    <div className="stack" style={{ gap: 16 }}>
      <div className="card">
        <div className="run-head">
          {result ? <FileText size={20} className="muted" /> : error ? <XCircle size={20} style={{ color: "var(--danger)" }} /> : <Loader2 size={20} className="spin" style={{ color: "var(--brand)" }} />}
          <div>
            <div className="file">{filename}</div>
            <div className="muted small">
              {result ? "Finished" : error ? "Stopped" : "Working"} · step {Math.min(completed + (result || error ? 0 : 1), defs.length)} of {defs.length} ·{" "}
              <Elapsed startedAt={startedAt} done={!!result || !!error} finalMs={result?.processing_ms} />
              {tech && <> · <span className="mono">{runId || "starting…"}</span> · {model}</>}
            </div>
          </div>
          <span className="spacer" />
          {tech && result?.llm_traces?.some((t) => t.fallback_used) && <Chip tone="warning">rate-limit fallback used</Chip>}
          {pdfUrl && <button className="btn sm" onClick={() => openPdf(pdfUrl)}><ExternalLink size={14} /> Open PDF</button>}
        </div>
        <div className="progress" style={{ borderRadius: 0 }}><div style={{ width: `${(completed / defs.length) * 100}%` }} /></div>
      </div>

      {error && (
        <div className="callout danger"><div className="callout-title"><XCircle size={14} /> Something went wrong</div>{friendlyError(error)}{result ? " The invoice was saved and sent to a person for review." : ""}</div>
      )}
      {result && <DecisionBanner result={result} onGoReview={onGoReview} />}

      <div className="run-grid">
        <StageTimeline defs={defs} stages={stages} selected={sel} onSelect={(k) => { setSelected(k); setPinned(true); }} />
        <StageDetail stageKey={sel} def={def} ev={stages[sel]} result={result} />
        <aside className="card doc-pane">
          <div className="card-head"><div><h2>The invoice</h2><div className="sub">Exactly what was received</div></div></div>
          <div className="doc-pages">
            {previews.length ? previews.map((u) => <img key={u} src={u} alt="Invoice page" loading="lazy" />) : (
              <div className="doc-placeholder"><Loader2 className={result || error ? "" : "spin"} /></div>
            )}
          </div>
        </aside>
      </div>
    </div>
  );
}
