import { useEffect, useState } from "react";
import { RotateCcw, Save } from "lucide-react";
import { api } from "../api.js";
import { Card, Empty } from "../components/UI.jsx";

const FIELDS = [
  ["price_tolerance_percent", "Price tolerance (%)", "Variance vs PO balance allowed… (both limits must hold)", 0.1],
  ["price_tolerance_amount", "Price tolerance ($)", "…and the absolute cap on that variance.", 10],
  ["auto_approve_max_amount", "Auto-approval limit ($)", "Above this, a human signs off even if every check passes.", 1000],
  ["duplicate_window_days", "Duplicate window (days)", "Fingerprint / fuzzy duplicates are compared within this window.", 1],
  ["math_rounding_tolerance", "Rounding tolerance ($)", "Arithmetic differences below this are treated as rounding.", 0.01],
  ["po_match_min_score", "Implied-PO min score", "A PO inferred without a printed number must score at least this (0–1).", 0.05],
  ["po_match_min_gap", "Implied-PO min lead", "…and beat the runner-up by this much, otherwise a human picks.", 0.05],
];
const TOGGLES = [
  ["require_approved_vendor", "Block unapproved vendors", "Vendors pending onboarding are held instead of paid."],
  ["allow_implied_po_matching", "Allow implied PO matching", "If off, invoices without a printed PO are always held."],
  ["enable_llm_injection_classifier", "LLM injection classifier", "Second guardrail layer (gpt-oss-safeguard-20b) on top of the regex + hidden-text scan."],
];

export default function RulesPage({ notify, onReset }) {
  const [cfg, setCfg] = useState(null);
  const [saving, setSaving] = useState(false);
  useEffect(() => { api.rules().then(setCfg).catch((e) => notify(e.message)); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  if (!cfg) return <Empty title="Loading…" />;

  const save = async () => {
    const empty = FIELDS.find(([k]) => cfg[k] === "" || Number.isNaN(cfg[k]));
    if (empty) { notify(`Enter a number for “${empty[1]}”.`); return; }
    setSaving(true);
    try { setCfg(await api.saveRules(cfg)); notify("Policy saved — applies to the next run."); }
    catch (e) { notify(e.message); }
    finally { setSaving(false); }
  };

  return (
    <div className="stack" style={{ gap: 20 }}>
      <div className="page-head">
        <div>
          <h1>Rules & limits</h1>
          <p>Every threshold the decision depends on lives here, not in a prompt. Change one and re-run a scenario to see the decision move.</p>
        </div>
        <div className="toolbar">
          <button className="btn" onClick={onReset}><RotateCcw size={15} /> Reset demo data</button>
          <button className="btn primary" onClick={save} disabled={saving}><Save size={15} /> Save policy</button>
        </div>
      </div>
      <Card title="Thresholds">
        <div className="form-grid">
          {FIELDS.map(([k, label, help, step]) => (
            <div className="field" key={k}>
              <label htmlFor={k}>{label}</label>
              <input id={k} className="input" type="number" step={step} value={cfg[k]} onChange={(e) => setCfg({ ...cfg, [k]: e.target.value === "" ? "" : Number(e.target.value) })} />
              <div className="help">{help}</div>
            </div>
          ))}
        </div>
      </Card>
      <Card title="Controls">
        <div className="form-grid">
          {TOGGLES.map(([k, label, help]) => (
            <div className="field" key={k}>
              <label className="switch"><input type="checkbox" checked={!!cfg[k]} onChange={(e) => setCfg({ ...cfg, [k]: e.target.checked })} /> {label}</label>
              <div className="help">{help}</div>
            </div>
          ))}
        </div>
      </Card>
      <Card title="Decision order (fixed, first match wins)">
        <ol style={{ margin: 0, paddingLeft: 18, lineHeight: 1.9 }}>
          <li><b>Reject — duplicate:</b> identical file, exact or normalised invoice #, or content fingerprint already in the ledger.</li>
          <li><b>Reject — return to vendor:</b> mandatory fields missing, or arithmetic doesn't reconcile (unless there is also a fraud signal: then it's held for a person instead).</li>
          <li><b>Hold for review:</b> any guardrail, grounding, bank-change, vendor, PO, tolerance, authority or near-duplicate failure.</li>
          <li><b>Approve with note:</b> payable, but something deserves an audit note (implied PO, OCR, variance within tolerance…).</li>
          <li><b>Auto-approve:</b> every control passed.</li>
        </ol>
      </Card>
    </div>
  );
}
