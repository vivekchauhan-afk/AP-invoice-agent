import { useEffect, useRef, useState } from "react";
import { ChevronDown, Eye, FileUp, ListChecks, Play, UploadCloud } from "lucide-react";
import RunView from "../components/RunView.jsx";
import { decisionMeta } from "../format.js";
import { useTech } from "../prefs.js";
import { Chip } from "../components/UI.jsx";

const TONE_BORDER = { success: "var(--success)", warning: "var(--warning)", danger: "var(--danger)" };

function HowItWorks() {
  const steps = [
    [FileUp, "1. Pick an invoice", "Choose a prepared example below, or upload any invoice PDF."],
    [Eye, "2. Watch every check", "Ten checks run live — reading, fraud signals, totals, purchase order, duplicates."],
    [ListChecks, "3. Get a clear decision", "Pay, pay with a note, send to a person, or reject — always with the reason."],
  ];
  return (
    <div className="grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 12 }}>
      {steps.map(([Icon, title, text]) => (
        <div key={title} className="card card-pad row-flex" style={{ alignItems: "flex-start", flexWrap: "nowrap", gap: 12 }}>
          <div className="brand-mark" style={{ width: 32, height: 32, flex: "none" }}><Icon size={16} /></div>
          <div><div style={{ fontWeight: 600 }}>{title}</div><div className="small muted">{text}</div></div>
        </div>
      ))}
    </div>
  );
}

export default function ProcessPage({ defs, samples, run, busy, onRun, onGoReview, model, setModel, effort, setEffort }) {
  const tech = useTech();
  const fileRef = useRef(null);
  const [over, setOver] = useState(false);
  const [showGallery, setShowGallery] = useState(!run);
  const [fileError, setFileError] = useState(null);

  // Collapse the examples while a run is on screen so the run gets the whole page.
  useEffect(() => { setShowGallery(!run); }, [run?.runId, run?.filename]); // eslint-disable-line react-hooks/exhaustive-deps

  const pickFile = (f) => {
    if (!f) return;
    if (!f.name.toLowerCase().endsWith(".pdf")) {
      setFileError("That file isn't a PDF. Please choose a PDF invoice.");
      return;
    }
    if (f.size > 15 * 1024 * 1024) {
      setFileError("That file is larger than 15 MB.");
      return;
    }
    setFileError(null);
    onRun({ file: f });
  };

  return (
    <div className="stack" style={{ gap: 20 }}>
      <div className="page-head">
        <div>
          <h1>Process an invoice</h1>
          <p>From PDF to a clear, explained decision — every check visible as it happens.</p>
        </div>
        <div className="toolbar">
          {run && !showGallery && (
            <button className="btn primary" disabled={busy} onClick={() => setShowGallery(true)}>
              <Play size={15} /> Process another invoice
            </button>
          )}
          {tech && (
            <>
              <select className="select" value={model} onChange={(e) => setModel(e.target.value)} disabled={busy} aria-label="Extraction model">
                <option value="openai/gpt-oss-120b">gpt-oss-120b (accurate)</option>
                <option value="openai/gpt-oss-20b">gpt-oss-20b (fast)</option>
              </select>
              <select className="select" value={effort} onChange={(e) => setEffort(e.target.value)} disabled={busy} aria-label="Reasoning effort">
                <option value="low">low reasoning</option>
                <option value="medium">medium reasoning</option>
                <option value="high">high reasoning</option>
              </select>
            </>
          )}
        </div>
      </div>

      {showGallery && (
        <>
          {!run && <HowItWorks />}
          <div className="row-flex" style={{ justifyContent: "space-between" }}>
            <h2>Example invoices</h2>
            {run && <button className="btn ghost sm" onClick={() => setShowGallery(false)}><ChevronDown size={14} style={{ transform: "rotate(180deg)" }} /> Hide examples</button>}
          </div>
          <div className="scenarios">
            {samples.map((s) => {
              const m = decisionMeta(s.expected_decision);
              return (
                <button key={s.id} className="scenario" disabled={busy} onClick={() => onRun({ sample: s.filename })}
                  style={{ borderTop: `3px solid ${TONE_BORDER[s.badge_tone] || "var(--border)"}` }}>
                  <div className="row-flex" style={{ justifyContent: "space-between" }}>
                    <span className="chip">{s.badge}</span>
                    <Chip tone={m.tone}>Expected: {m.short}</Chip>
                  </div>
                  <div className="title">{s.title}</div>
                  <div className="subtitle">{s.demo_story || s.subtitle}</div>
                  <div className="foot"><Play size={13} /> Run this example</div>
                </button>
              );
            })}
            <div
              className={`dropzone ${over ? "over" : ""}`}
              onClick={() => !busy && fileRef.current?.click()}
              onKeyDown={(e) => { if ((e.key === "Enter" || e.key === " ") && !busy) fileRef.current?.click(); }}
              onDragOver={(e) => { e.preventDefault(); setOver(true); }}
              onDragLeave={() => setOver(false)}
              onDrop={(e) => { e.preventDefault(); setOver(false); if (!busy) pickFile(e.dataTransfer.files?.[0]); }}
              role="button" tabIndex={0} aria-label="Upload your own invoice PDF"
            >
              <UploadCloud size={26} />
              <div style={{ fontWeight: 600 }}>Upload your own invoice</div>
              <div className="small">Drop a PDF here or click to choose · up to 15 MB</div>
              {fileError && <div className="small" style={{ color: "var(--danger)", fontWeight: 600 }}>{fileError}</div>}
              <input ref={fileRef} type="file" accept="application/pdf,.pdf" hidden onChange={(e) => { pickFile(e.target.files?.[0]); e.target.value = ""; }} />
            </div>
          </div>
        </>
      )}

      {run && <RunView run={run} defs={defs} onGoReview={onGoReview} />}
    </div>
  );
}
