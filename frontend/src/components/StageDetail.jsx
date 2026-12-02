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

function Extracted({ x, trace }) {
  const tech = useTech();
  if (!x) return null;
  return (
    <div className="stack">
      <div className="grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))" }}>
        <KV items={[
          ["Document type", DOC_TYPE[x.document_type] || x.document_type],
          ["Vendor", x.vendor_name], ["Invoice #", x.invoice_number],
          ["Invoice date", x.invoice_date], ["Due date", x.due_date], ["Payment terms", x.payment_terms],
        ]} />
        <KV items={[
          ["PO number", x.po_number_explicit], ["PO clues", x.po_reference_clues?.length ? x.po_reference_clues.join(" · ") : null],
          ["Tax", { separated: "shown separately", embedded: "included in prices", exempt_or_zero: "none / exempt", unclear: "unclear" }[x.tax_treatment]],
          ["Pay to (bank)", x.remit_bank_account ? `${x.remit_bank_name || ""} ${x.remit_bank_account}` : null],
          ["Currency", x.currency], tech && ["Model confidence", pct((x.extraction_confidence || 0) * 100)],
        ]} />
      </div>
      <div className="table-wrap card" style={{ boxShadow: "none" }}>
        <table className="table">
          <thead><tr><th>Line item</th><th className="num">Qty</th><th className="num">Unit price</th><th className="num">Line total</th></tr></thead>
          <tbody>
            {x.line_items?.length ? x.line_items.map((li, i) => (
              <tr key={i}>
                <td>{li.description} {li.is_bundled && <Chip tone="info">bundled</Chip>} {li.tax_included_in_line && <Chip>tax incl.</Chip>}</td>
                <td className="num">{li.quantity ?? "—"}</td>
                <td className="num">{money(li.unit_price, x.currency)}</td>
                <td className="num">{money(li.line_total, x.currency)}</td>
              </tr>
            )) : <tr><td colSpan={4} className="muted">No line items found</td></tr>}
            <tr><td className="right muted" colSpan={3}>Subtotal</td><td className="num">{money(x.subtotal, x.currency)}</td></tr>
            <tr><td className="right muted" colSpan={3}>Tax {x.tax_rate_percent ? `(${x.tax_rate_percent}%)` : ""}</td><td className="num">{money(x.tax_amount, x.currency)}</td></tr>
            {x.shipping_or_fees ? <tr><td className="right muted" colSpan={3}>Fees</td><td className="num">{money(x.shipping_or_fees, x.currency)}</td></tr> : null}
            <tr><td className="right" colSpan={3}><b>Total</b></td><td className="num"><b>{money(x.total_amount, x.currency)}</b></td></tr>
          </tbody>
        </table>
      </div>
      {x.missing_critical_fields?.length > 0 && (
        <div className="callout warning"><div className="callout-title"><AlertTriangle size={14} /> Not found on the invoice</div>{x.missing_critical_fields.map((f) => f.replaceAll("_", " ")).join(", ")}</div>
      )}
      {x.extraction_notes?.length > 0 && (
        <Section title="Notes from the AI"><ul style={{ margin: 0, paddingLeft: 18 }}>{x.extraction_notes.map((n, i) => <li key={i} className="small">{n}</li>)}</ul></Section>
      )}
      <Trace trace={trace} />
    </div>
  );
}

function POMatch({ p }) {
  const tech = useTech();
  if (!p) return null;
  const pm = p.po_match || {};
  const f = p.financial_summary || {};
  const [tone, word] = PO_METHOD[pm.match_method] || ["", pm.match_method];
  return (
    <div className="stack">
      <div className="row-flex">
        <Chip tone={tone}>{word}</Chip>
        {pm.po_number && <span className="mono" style={{ fontWeight: 600 }}>{pm.po_number}</span>}
        {pm.po_data && <span className="muted small">{pm.po_data.description}</span>}
      </div>
      {pm.rationale && pm.match_method !== "explicit_po_lookup" && <div className="small muted">{pm.rationale}</div>}
      {f.po_total != null && (
        <Section title="Money on this purchase order">
          <div className="grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(130px, 1fr))", gap: 10 }}>
            {[
              ["PO total", money(f.po_total)], ["Already billed", money(f.previously_invoiced)],
              ["Left before this invoice", money(f.remaining_before)], ["This invoice", money(f.this_invoice_total)],
              ["Left after", money(f.remaining_after)],
              ["Difference", f.variance_amount != null ? `${money(f.variance_amount)} (${pct(f.variance_percent, 2)})` : "—"],
            ].map(([k, v]) => (
              <div key={k} className="card card-pad" style={{ padding: 10, boxShadow: "none" }}>
                <div className="muted small">{k}</div><div style={{ fontWeight: 600, fontVariantNumeric: "tabular-nums" }}>{v}</div>
              </div>
            ))}
          </div>
        </Section>
      )}
      {pm.candidates?.length > 0 && (
        <Section title={tech ? "Candidate scoring (0.35 vendor · 0.30 reference · 0.20 amount · 0.15 line items)" : "Purchase orders considered"}>
          <div className="table-wrap card" style={{ boxShadow: "none" }}>
            <table className="table">
              <thead><tr><th>PO</th><th>Match</th><th className="num">Vendor</th><th className="num">Reference</th><th className="num">Amount</th><th className="num">Items</th></tr></thead>
              <tbody>
                {pm.candidates.map((c) => (
                  <tr key={c.po_number}>
                    <td><div className="mono" style={{ fontWeight: 600 }}>{c.po_number}</div><div className="small muted">{c.description}</div></td>
                    <td><div className="row-flex"><ScoreBar value={c.score} /> <span className="mono small">{Math.round(c.score * 100)}%</span></div></td>
                    {["vendor", "reference", "amount", "line_items"].map((k) => <td key={k} className="num mono small">{Math.round((c.breakdown?.[k] ?? 0) * 100)}%</td>)}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Section>
      )}
      <CheckList checks={p.checks} />
    </div>
  );
}

export default function StageDetail({ stageKey, def, ev, result }) {
  const tech = useTech();
  const Icon = STAGE_ICON[stageKey] || FileSearch;
  const p = ev?.payload;
  const traces = result?.llm_traces || [];
  let body = null;

  if (!ev) body = <Empty title="Waiting to start" />;
  else if (ev.status === "running") body = <Empty icon={Loader2} title="Working on it…">{ev.summary}</Empty>;
  else if (ev.status === "skipped") body = <Empty title="Not needed">{ev.summary}</Empty>;
  else if (!p) {
    body = <div className={`callout ${ev.status === "failed" ? "danger" : "warning"}`}>{ev.summary}</div>;
  } else if (stageKey === "intake") {
    body = (
      <div className="table-wrap card" style={{ boxShadow: "none" }}>
        <table className="table"><thead><tr><th>Check</th><th>Result</th><th>Detail</th></tr></thead>
          <tbody>{(p.file_checks || []).map((c) => (
            <tr key={c.check}><td>{c.check}</td><td><Chip tone={c.status === "PASS" ? "success" : "danger"}>{c.status === "PASS" ? "OK" : "Problem"}</Chip></td><td className="muted">{c.detail}</td></tr>
          ))}</tbody>
        </table>
      </div>
    );
  } else if (stageKey === "ingest") {
    body = (
      <div className="stack">
        <KV items={[
          ["Type", <Chip tone={p.extraction_method === "digital_text" ? "success" : "warning"}>{p.extraction_method === "digital_text" ? "Digital PDF (text layer)" : "Scanned image (read with OCR)"}</Chip>],
          ["Pages", p.page_count],
          p.ocr_confidence != null && ["OCR confidence", pct(p.ocr_confidence * 100, 1)],
          tech && ["Characters", `${p.digital_char_count} digital · ${p.ocr_char_count} OCR`],
          tech && ["SHA-256", <span className="mono small">{p.file_sha256?.slice(0, 24)}…</span>],
        ]} />
        {p.hidden_text && (
          <div className="callout danger">
            <div className="callout-title"><Eye size={14} /> Text a person can't see (tiny or near-white font)</div>
            <div className="mono small">{p.hidden_text}</div>
          </div>
        )}
        {p.ingest_notes?.length > 0 && <Section title="Notes"><ul style={{ margin: 0, paddingLeft: 18 }}>{p.ingest_notes.map((n, i) => <li key={i} className="small">{n}</li>)}</ul></Section>}
        <details className="disclosure"><summary><ScanText size={14} /> Show the text that was read</summary><div className="body"><pre className="code">{p.raw_text}</pre></div></details>
      </div>
    );
  } else if (stageKey === "guard") {
    body = (
      <div className="stack">
        {p.injection_findings?.length > 0 ? (
          <div className="stack" style={{ gap: 8 }}>
            {p.injection_findings.map((f, i) => {
              const [lt, lw] = INJ_LAYER[f.layer] || ["", f.layer];
              return (
                <div key={i} className="callout danger">
                  <div className="callout-title"><ShieldAlert size={14} /> {INJ_RULE[f.rule] || f.rule} <Chip tone={lt}>{lw}</Chip></div>
                  <div className="mono small">“{f.snippet}”</div>
                </div>
              );
            })}
          </div>
        ) : (
          <div className="callout success"><div className="callout-title"><CheckCircle2 size={14} /> Nothing suspicious</div>No text trying to instruct the AI, and no invisible text.</div>
        )}
        <KV items={[
          ["AI safety check", <Chip tone={p.classifier_status === "flagged" ? "danger" : p.classifier_status === "clean" ? "success" : ""}>
            {{ flagged: "flagged", clean: "clean", skipped: "skipped (busy) — pattern checks still ran", error: "unavailable — pattern checks still ran", disabled: "turned off" }[p.classifier_status] || p.classifier_status}</Chip>],
          tech && ["Classifier rationale", p.classifier_rationale],
        ]} />
        <CheckList checks={p.checks} />
        <Trace trace={traces.find((t) => t.stage === "injection_classifier")} />
      </div>
    );
  } else if (stageKey === "extract") {
    body = <Extracted x={p} trace={traces.find((t) => t.stage === "extraction")} />;
  } else if (stageKey === "grounding") {
    body = <div className="stack"><CheckList checks={p.checks} /><Grounding fields={p.fields} /></div>;
  } else if (stageKey === "vendor") {
    body = (
      <div className="stack">
        <KV items={[
          ["Vendor on file", p.canonical_name ? `${p.canonical_name}${tech ? ` (${p.vendor_id})` : ""}` : "Not found"],
          ["Status", p.approval_status && <Chip tone={p.approval_status === "APPROVED" ? "success" : "danger"}>{p.approval_status.toLowerCase().replace("_", " ")}</Chip>],
          ["Matched by", { tax_id_match: "tax ID", exact_name: "exact name", alias_match: "known alias", fuzzy_match: "similar name", none: "—" }[p.match_method]],
          ["Bank account", <Chip tone={p.bank_check === "mismatch" ? "danger" : p.bank_check === "match" ? "success" : ""}><Landmark size={12} />
            {{ match: "matches our records", mismatch: "DIFFERENT from our records", not_on_invoice: "not on invoice — we'll use the one on file", no_master_record: "no record to compare" }[p.bank_check]}</Chip>],
        ]} />
        <CheckList checks={p.checks} />
      </div>
    );
  } else if (stageKey === "math") {
    body = (
      <div className="stack">
        <div className="table-wrap card" style={{ boxShadow: "none" }}>
          <table className="table"><thead><tr><th></th><th className="num">On the invoice</th><th className="num">Our calculation</th></tr></thead>
            <tbody>
              <tr><td>Sum of line items</td><td className="num">—</td><td className="num">{money(p.line_items_sum)}</td></tr>
              <tr><td>Before tax</td><td className="num">{money(p.stated_subtotal)}</td><td className="num">{money(p.computed_pre_tax)}</td></tr>
              <tr><td>Tax</td><td className="num">{money(p.stated_tax)}</td><td className="num">{money(p.computed_tax)}</td></tr>
              <tr><td><b>Total</b></td><td className="num"><b>{money(p.stated_total)}</b></td><td className="num"><b>{money(p.computed_total)}</b></td></tr>
              {p.discrepancy_amount ? <tr><td style={{ color: "var(--danger)" }}>Difference</td><td /><td className="num" style={{ color: "var(--danger)" }}>{money(p.discrepancy_amount)}</td></tr> : null}
            </tbody>
          </table>
        </div>
        <CheckList checks={p.checks} />
      </div>
    );
  } else if (stageKey === "po_match") body = <POMatch p={p} />;
  else if (stageKey === "duplicate") {
    body = (
      <div className="stack">
        <div className={`callout ${p.is_duplicate ? "danger" : p.is_suspected ? "warning" : "success"}`}>
          <div className="callout-title">{p.is_duplicate ? <XCircle size={14} /> : p.is_suspected ? <AlertTriangle size={14} /> : <CheckCircle2 size={14} />}
            {p.is_duplicate ? "Already received" : p.is_suspected ? "Possible duplicate" : "Not a duplicate"}
            {p.match_tier && <Chip>{DUP_TIER[p.match_tier] || p.match_tier}</Chip>}
          </div>
          {p.reason}
        </div>
        {p.matched_run_id && <KV items={[["Earlier invoice #", p.matched_invoice_number], ["Earlier date", p.matched_date], ["Earlier amount", money(p.matched_amount)],
          tech && ["Matched run", <span className="mono">{p.matched_run_id}</span>], p.similarity != null && ["Similarity", pct(p.similarity * 100)]]} />}
      </div>
    );
  } else if (stageKey === "decision") {
    const checks = result?.rule_checks || [];
    const order = { FAIL: 0, WARN: 1, PASS: 2 };
    body = (
      <div className="stack">
        <Section title={`Every check (${checks.filter((c) => c.status === "PASS").length} OK · ${checks.filter((c) => c.status !== "PASS").length} flagged)`}>
          <CheckList checks={[...checks].sort((a, b) => order[a.status] - order[b.status])} />
        </Section>
        <Trace trace={traces.find((t) => t.stage === "explanation")} />
      </div>
    );
  }

  return (
    <section className="card stage-detail" key={stageKey}>
      <div className="card-head">
        <div>
          <h2><Icon size={17} /> {def?.index}. {def?.title}</h2>
          <div className="sub">{WHY[stageKey]}</div>
        </div>
        {ev?.duration_ms != null && <span className="muted small nowrap">{ms(ev.duration_ms)}</span>}
      </div>
      <div className="card-pad">{body}</div>
    </section>
  );
}
