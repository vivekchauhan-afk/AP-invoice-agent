import { useState } from "react";
import { ArrowRight, Braces, ChevronDown, FileText, Mail, Sparkles } from "lucide-react";
import { decisionMeta, money, reasonText } from "../format.js";
import { useTech } from "../prefs.js";
import { Chip } from "./UI.jsx";

/** The output of the process, written for an AP manager: verdict → why → what to do. */
export default function DecisionBanner({ result, onGoReview }) {
  const tech = useTech();
  const [tab, setTab] = useState(null);
  const [showWhy, setShowWhy] = useState(false);
  const d = result.decision;
  const m = decisionMeta(d.decision);
  // after the admin's review, colour and icon follow the final outcome
  const finalMeta = result.review_status === "APPROVED" ? decisionMeta("AUTO_APPROVE")
    : result.review_status === "REJECTED" ? decisionMeta("REJECT_INCOMPLETE") : m;
  const Icon = finalMeta.icon;
  const labels = result.reason_labels || {};
  const cur = result.extracted?.currency || "USD";
  const notInvoice = d.reason_codes?.includes("NOT_AN_INVOICE");
  const [copied, setCopied] = useState(false);
  // A held invoice's final outcome is the admin's decision — show that, not the original "needs review".
  const review = result.review_status;
  const byWho = result.reviewed_by || "the admin";
  const headline = notInvoice ? "Not an invoice — nothing to pay"
    : review === "APPROVED" ? `Approved by ${byWho} — safe to pay`
    : review === "REJECTED" ? `Rejected by ${byWho} — don't pay`
    : review === "PENDING" && !onGoReview ? "Waiting for the admin's review"
    : m.headline;
  const nextAction = review === "APPROVED"
    ? "The admin checked the flagged items and approved it: it's queued for payment and the PO balance was updated."
    : review === "REJECTED"
      ? "The admin rejected it after review, so it won't be paid. See the admin's note for what the vendor must fix."
      : d.recommended_next_action;
  const copyEmail = async () => {
    try {
      await navigator.clipboard.writeText(`${d.communication_draft.subject}\n\n${d.communication_draft.body}`);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      window.alert("Couldn't copy automatically: select the text and copy it instead.");
    }
  };

  const primary =
    d.decision === "HOLD_FOR_REVIEW" && result.review_status === "PENDING" && onGoReview
      ? { label: "Open in review queue", icon: ArrowRight, onClick: onGoReview, cls: "primary" }
      : d.erp_voucher_payload
        ? { label: tab === "erp" ? "Hide payment voucher" : "View payment voucher", icon: Braces, onClick: () => setTab(tab === "erp" ? null : "erp"), cls: "" }
        : null;

  return (
    <div className="stack" style={{ gap: 10 }}>
      <div className={`decision ${finalMeta.tone}`}>
        <div className="decision-icon"><Icon size={24} /></div>
        <div>
          <div className="row-flex">
            <span className="decision-label">{headline}</span>
            {tech && <Chip className="code">{d.decision}</Chip>}
            {review === "PENDING" && onGoReview && <Chip tone="warning">waiting for an admin</Chip>}
          </div>
          {result.review_note && <div className="small" style={{ marginTop: 4 }}><b>Admin's note:</b> {result.review_note}</div>}
          <div className="muted small" style={{ marginTop: 2 }}>
            {notInvoice ? "This document was not a bill, so nothing was matched or paid."
              : review === "APPROVED" ? "The system held it for these reasons; the admin reviewed them and approved payment."
              : review === "REJECTED" ? "The system held it for these reasons; the admin reviewed them and rejected it."
              : review === "PENDING" && !onGoReview ? "Not paid yet. The admin will check it and make the final decision."
              : m.sub}
          </div>

          {d.reason_codes?.length > 0 && (
            <div style={{ marginTop: 10 }}>
              <div className="section-title" style={{ marginBottom: 6 }}>Why</div>
              <ul style={{ margin: 0, paddingLeft: 18, lineHeight: 1.7 }}>
                {d.reason_codes.map((r) => (
                  <li key={r}>{labels[r] || reasonText(r)}{tech && <span className="mono faint small"> · {r}</span>}</li>
                ))}
              </ul>
            </div>
          )}

          <div className="callout" style={{ marginTop: 12, background: "var(--surface)" }}>
            <div className="callout-title"><ArrowRight size={14} /> What happens next</div>
            {nextAction}
          </div>

          <button className="btn ghost sm" style={{ marginTop: 8, paddingLeft: 0 }} onClick={() => setShowWhy(!showWhy)} aria-expanded={showWhy}>
            <ChevronDown size={14} style={{ transform: showWhy ? "rotate(180deg)" : "none", transition: "transform .15s" }} />
            {showWhy ? "Hide" : "Read"} the full explanation
            {d.explanation_source === "llm_verified"
              ? <Chip tone="brand" title="Written by AI; every number was checked against the verified facts"><Sparkles size={12} /> AI-written, fact-checked</Chip>
              : <Chip title="Standard explanation (AI unavailable or its numbers failed the fact-check)"><FileText size={12} /> standard explanation</Chip>}
          </button>
          {showWhy && (
            <div className="small" style={{ marginTop: 6, maxWidth: 900 }}>
              <p style={{ margin: "0 0 6px" }}>{d.executive_summary}</p>
              {d.reasoning_bullets?.length > 0 && (
                <ul style={{ margin: 0, paddingLeft: 18 }}>{d.reasoning_bullets.map((b, i) => <li key={i}>{b}</li>)}</ul>
              )}
            </div>
          )}
        </div>

        <div className="decision-amount">
          <div className="muted small">Invoice total</div>
          <div className="big">{money(result.extracted?.total_amount, cur)}</div>
          {d.financial_summary?.savings_protected > 0 && review !== "APPROVED" && (
            <div className="small" style={{ color: "var(--danger)", fontWeight: 600 }}>
              {money(d.financial_summary.savings_protected)} not paid
            </div>
          )}
          <div className="stack" style={{ gap: 6, marginTop: 12, alignItems: "flex-end" }}>
            {primary && (
              <button className={`btn ${primary.cls}`} onClick={primary.onClick}><primary.icon size={15} /> {primary.label}</button>
            )}
            {d.communication_draft && (
              <button className={`btn sm ${tab === "mail" ? "primary" : ""}`} onClick={() => setTab(tab === "mail" ? null : "mail")}>
                <Mail size={14} /> {tab === "mail" ? "Hide" : "View"} email draft
              </button>
            )}
          </div>
        </div>
      </div>

      {tab === "erp" && d.erp_voucher_payload && (
        <div className="card card-pad">
          <div className="section-title">Payment voucher — ready to post to the ERP</div>
          {tech ? <pre className="code">{JSON.stringify(d.erp_voucher_payload, null, 2)}</pre> : (
            <div className="grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))", gap: 10 }}>
              {[
                ["Vendor", d.erp_voucher_payload.vendor_name], ["Invoice #", d.erp_voucher_payload.invoice_number],
                ["PO", d.erp_voucher_payload.po_number], ["Cost center", d.erp_voucher_payload.cost_center],
                ["GL account", d.erp_voucher_payload.gl_account], ["Terms", d.erp_voucher_payload.payment_terms],
                ["Net", money(d.erp_voucher_payload.net_amount, cur)], ["Tax", money(d.erp_voucher_payload.tax_amount, cur)],
                ["Gross to pay", money(d.erp_voucher_payload.gross_amount, cur)], ["Pay to", d.erp_voucher_payload.remit_to],
              ].map(([k, v]) => (
                <div key={k}><div className="muted small">{k}</div><div style={{ fontWeight: 600 }}>{v || "—"}</div></div>
              ))}
            </div>
          )}
        </div>
      )}
      {tab === "mail" && d.communication_draft && (
        <div className="card card-pad stack" style={{ gap: 6 }}>
          <div className="section-title">Email draft — nothing is sent automatically</div>
          <div className="small"><span className="muted">To:</span> <b>{d.communication_draft.recipient}</b></div>
          <div className="small"><span className="muted">Subject:</span> <b>{d.communication_draft.subject}</b></div>
          <pre className="code" style={{ fontFamily: "inherit", fontSize: 13 }}>{d.communication_draft.body}</pre>
          <div><button className="btn sm" onClick={copyEmail}>{copied ? "Copied ✓" : "Copy email"}</button></div>
        </div>
      )}
    </div>
  );
}
