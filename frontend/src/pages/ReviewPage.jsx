import { useEffect, useState } from "react";
import { CheckCircle2, ClipboardCheck, ExternalLink, XCircle } from "lucide-react";
import { api } from "../api.js";
import { ago, money, reasonText, when } from "../format.js";
import { Card, Chip, CheckList, DecisionChip, Empty } from "../components/UI.jsx";

function ReviewCard({ run, labels, onDone, onOpenRun, notify, user }) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const res = run.result || {};
  const issues = (res.rule_checks || []).filter((c) => c.status === "FAIL");
  const cands = res.po_match?.candidates || [];

  const act = async (action) => {
    setBusy(true);
    try {
      await api.review(run.run_id, { action, note });
      notify(action === "approve" ? `Approved ${run.invoice_number || run.run_id} — PO balance updated.` : `Rejected ${run.invoice_number || run.run_id}.`);
      onDone();
    } catch (e) {
      notify(e.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="card review-card">
      <div className="left stack">
        <div className="row-flex">
          <h2>{run.vendor_name_extracted || "Unknown vendor"}</h2>
          <span className="mono muted">{run.invoice_number || "no invoice #"}</span>
          <span className="spacer" />
          <b style={{ fontVariantNumeric: "tabular-nums" }}>{money(run.total_amount, run.currency)}</b>
        </div>
        <div className="row-flex small muted">
          <Chip tone="warning">waiting {ago(run.created_at)}</Chip>
          <span>submitted by <b>{run.submitted_by || "—"}</b> · {when(run.created_at)}</span>·<span>PO {run.po_number || "not matched"}</span>
          <button className="btn ghost sm" onClick={() => onOpenRun(run.run_id)}><ExternalLink size={13} /> See all checks</button>
        </div>
        <div className="row-flex" style={{ gap: 6 }}>
          {run.reason_codes.map((r) => <Chip key={r} tone="warning" title={labels[r] || r}>{reasonText(r)}</Chip>)}
        </div>
        <div className="small">{res.decision?.recommended_next_action}</div>
        <div className="section-title" style={{ marginTop: 4 }}>What needs checking</div>
        <CheckList checks={issues} />
        {cands.length > 0 && !res.po_match?.matched && (
          <div className="small">
            <div className="section-title">Closest purchase orders</div>
            {cands.map((c) => <div key={c.po_number}><span className="mono">{c.po_number}</span> · score {c.score.toFixed(2)} · <span className="muted">{c.description}</span></div>)}
          </div>
        )}
      </div>
      <div className="right">
        <div className="section-title">Your decision</div>
        <textarea className="textarea" placeholder="Why are you approving or rejecting? (saved in the audit trail)" value={note} onChange={(e) => setNote(e.target.value)} />
        <div className="row-flex">
          <button className="btn success" disabled={busy} onClick={() => act("approve")}><CheckCircle2 size={15} /> Approve & pay</button>
          <button className="btn danger" disabled={busy} onClick={() => act("reject")}><XCircle size={15} /> Reject</button>
        </div>
        <div className="small muted">Your decision is final. The user who submitted this invoice sees it, with your note.</div>
        {res.decision?.communication_draft && (
          <details className="disclosure">
            <summary>Suggested email</summary>
            <div className="body stack" style={{ gap: 4 }}>
              <div className="small"><span className="muted">To:</span> <b>{res.decision.communication_draft.recipient}</b></div>
              <div className="small"><span className="muted">Subject:</span> {res.decision.communication_draft.subject}</div>
              <pre className="code" style={{ fontFamily: "inherit" }}>{res.decision.communication_draft.body}</pre>
            </div>
          </details>
        )}
      </div>
    </section>
  );
}

export default function ReviewPage({ labels, onChanged, onOpenRun, notify, user }) {
  const [data, setData] = useState(null);
  const load = () => api.reviewQueue().then(setData).catch((e) => notify(e.message));
  useEffect(() => { load(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="stack" style={{ gap: 20 }}>
      <div className="page-head">
        <div>
          <h1>Review queue</h1>
          <p>Only invoices that need a person end up here — with the problem, the evidence and a suggested email ready. Approving one pays it and updates the purchase order.</p>
        </div>
        <div className="card card-pad small" style={{ minWidth: 220 }}>
          <div className="muted">Reviewing as</div>
          <div style={{ fontWeight: 600 }}>{user.display_name}</div>
          <div className="muted">Your name is recorded on every decision.</div>
        </div>
      </div>
      {!data ? <Empty title="Loading…" /> : data.pending.length === 0 ? (
        <div className="card"><Empty icon={ClipboardCheck} title="Nothing waiting">Invoices that need a person will appear here.</Empty></div>
      ) : (
        data.pending.map((r) => (
          <ReviewCard key={r.run_id} run={r} labels={labels} notify={notify} user={user} onOpenRun={onOpenRun} onDone={() => { load(); onChanged(); }} />
        ))
      )}
      {data?.resolved?.length > 0 && (
        <Card title="Already reviewed" pad={false}>
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>Invoice</th><th>Submitted by</th><th>Vendor</th><th className="num">Amount</th><th>System decision</th><th>Reviewer</th><th>Note</th><th>When</th></tr></thead>
              <tbody>
                {data.resolved.map((r) => (
                  <tr key={r.run_id} className="clickable" onClick={() => onOpenRun(r.run_id)}>
                    <td className="mono small">{r.invoice_number || "—"}</td>
                    <td className="small">{r.submitted_by || "—"}</td>
                    <td className="small">{r.vendor_name_extracted}</td>
                    <td className="num">{money(r.total_amount, r.currency)}</td>
                    <td><DecisionChip code={r.decision} /></td>
                    <td><Chip tone={r.review_status === "APPROVED" ? "success" : "danger"}>{r.review_status.toLowerCase()}</Chip> <span className="small muted">{r.reviewed_by}</span></td>
                    <td className="small">{r.review_note || <span className="faint">—</span>}</td>
                    <td className="small nowrap">{when(r.reviewed_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </div>
  );
}
