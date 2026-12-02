import {
  AlertTriangle, Bot, Building2, Calculator, CheckCircle2, Copy, Eye, FileCheck2, FileSearch, Fingerprint,
  Landmark, Loader2, Scale, ScanText, ShieldAlert, XCircle,
} from "lucide-react";
import { money, ms, pct } from "../format.js";
import { useTech } from "../prefs.js";
import { Chip, CheckList, Empty, KV, ScoreBar } from "./UI.jsx";

const STAGE_ICON = {
  intake: FileCheck2, ingest: ScanText, guard: ShieldAlert, extract: Bot, grounding: FileSearch,
  vendor: Building2, math: Calculator, po_match: Scale, duplicate: Copy, decision: Fingerprint,
};

// One sentence per stage: what it does and why it matters — written for an AP manager.
const WHY = {
  intake: "Makes sure the file is a real, readable PDF before anything else happens.",
  ingest: "Reads the text from the PDF. Scanned paper invoices are straightened and read with OCR. Text hidden from human eyes is pulled out separately.",
  guard: "Invoices come from outside the company. Anything written to trick an AI into approving a payment is flagged.",
  extract: "The AI's only job: read the invoice into structured fields. It is told never to guess — anything missing stays empty.",
  grounding: "Confirms this is really an invoice, and that every value the AI read actually appears on the PDF — so a misread or invented number can't slip through.",
  vendor: "Checks the vendor is approved and that the bank account matches our records — a changed bank account is the most common invoice fraud.",
  math: "Re-adds every line, the tax and the total. The AI's arithmetic is never trusted.",
  po_match: "Finds the purchase order this invoice belongs to and checks there is enough money left on it.",
  duplicate: "Compares against every invoice already received — including re-sent copies with a slightly changed number.",
  decision: "Fixed rules make the decision. The AI only writes the explanation, and every number in it is fact-checked.",
};

const FIELD_LABEL = {
  vendor_name: "Vendor name", invoice_number: "Invoice number", po_number_explicit: "PO number", vendor_tax_id: "Tax ID",
  remit_bank_account: "Bank account", invoice_date: "Invoice date", total_amount: "Total", subtotal: "Subtotal",
  tax_amount: "Tax", shipping_or_fees: "Fees",
};
const fieldLabel = (f) => {
  if (FIELD_LABEL[f]) return FIELD_LABEL[f];
  const m = /^line_(\d+)\.(.+)$/.exec(f);
  return m ? `Line ${m[1]} ${m[2].replace("_", " ")}` : f.replaceAll("_", " ");
};
const GROUND = {
  verified: ["success", "Found on PDF", CheckCircle2], not_found: ["danger", "Not on PDF", XCircle],
  normalized: ["info", "Reformatted", null], skipped: ["", "Not present", null],
};
const INJ_RULE = {
  override_instructions: "Tries to override the rules", addressed_to_ai: "Addressed to an AI / automated system",
  ai_directive: "Orders the AI to approve or pay", decision_tampering: "Tries to set the outcome",
  decision_keyword: "Uses our internal decision codes", role_play: "Jailbreak / role-play phrasing",
  suppress_review: "Asks us to skip checks", safeguard_policy_violation: "Flagged by the AI safety model",
};
const INJ_LAYER = { hidden_text: ["danger", "in invisible text"], regex: ["warning", "in visible text"], llm_classifier: ["brand", "AI safety model"] };
const PO_METHOD = {
  explicit_po_lookup: ["success", "PO number printed on the invoice"], implied_scored_match: ["info", "PO worked out (no number printed)"],
  ambiguous: ["warning", "Several POs could match"], unmatched: ["danger", "No matching PO"],
};
const DUP_TIER = {
  file_hash: "identical file", exact_invoice_id: "same invoice number", normalized_invoice_id: "same number, different format",
  content_fingerprint: "same vendor, PO and amount", fuzzy_near_duplicate: "very similar invoice",
};
const DOC_TYPE = { invoice: "Invoice", credit_note: "Credit note", purchase_order: "Purchase order", receipt: "Receipt", quote: "Quote", other: "Not an invoice" };

function Section({ title, children }) {
  return (
    <div>
      <div className="section-title">{title}</div>
      {children}
    </div>
  );
}

function Trace({ trace }) {
  const tech = useTech();
  if (!trace || !tech) return null;
  return (
    <details className="disclosure">
      <summary>
        <Bot size={14} /> LLM call · <span className="mono">{trace.model}</span>
        {trace.fallback_used && <Chip tone="warning">fallback from {trace.requested_model}</Chip>}
        <span className="spacer" />
        <span className="muted small">
          {ms(trace.latency_ms)} · {trace.prompt_tokens}+{trace.completion_tokens} tokens · {trace.attempts} attempt(s)
        </span>
      </summary>
      <div className="body stack">
        {trace.reasoning_text && (
          <div>
            <div className="section-title">Model reasoning (parsed)</div>
            <pre className="code">{trace.reasoning_text}</pre>
          </div>
        )}
        <div>
          <div className="section-title">Raw JSON output</div>
          <pre className="code">{trace.raw_json}</pre>
        </div>
      </div>
    </details>
  );
}

function Grounding({ fields = [] }) {
  const tech = useTech();
  return (
    <div className="table-wrap card" style={{ boxShadow: "none" }}>
      <table className="table">
        <thead>
          <tr><th>What the AI read</th><th>Value</th><th>On the PDF?</th><th>Where it appears</th></tr>
        </thead>
        <tbody>
          {fields.filter((g) => tech || g.status !== "skipped").map((g) => {
            const [tone, word, Icon] = GROUND[g.status] || ["", g.status, null];
            return (
              <tr key={g.field}>
                <td className="nowrap">{tech ? <span className="mono">{g.field}</span> : fieldLabel(g.field)}
                  {g.critical && <span title="Key field — if it isn't on the PDF, the invoice is held" style={{ color: "var(--danger)" }}> *</span>}</td>
                <td className="mono">{g.value === null || g.value === undefined ? <span className="faint">—</span> : String(g.value)}</td>
                <td><Chip tone={tone}>{Icon && <Icon size={12} />}{word}</Chip></td>
                <td className="small muted">{g.evidence ? <span className="mono">{g.evidence}</span> : g.note}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <div className="small muted" style={{ padding: "8px 12px" }}><span style={{ color: "var(--danger)" }}>*</span> key field — if it can't be found on the PDF, the invoice goes to a person.</div>
    </div>
  );
}

