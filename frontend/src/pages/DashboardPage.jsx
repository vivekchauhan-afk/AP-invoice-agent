import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Activity, Clock, Gauge, Hourglass, ShieldCheck, Wallet, XOctagon } from "lucide-react";
import { compactMoney, cssVar, decisionMeta, money, ms, reasonText, when } from "../format.js";
import { useTech } from "../prefs.js";
import { Card, Chip, DecisionChip, Empty, ReasonChips } from "../components/UI.jsx";

const ORDER = ["AUTO_APPROVE", "APPROVE_WITH_NOTE", "HOLD_FOR_REVIEW", "REJECT_DUPLICATE", "REJECT_INCOMPLETE"];

function Kpi({ icon: Icon, label, value, hint }) {
  return (
    <div className="card kpi">
      <div className="label"><Icon size={14} /> {label}</div>
      <div className="value">{value}</div>
      {hint && <div className="hint">{hint}</div>}
    </div>
  );
}

const tooltipStyle = { background: "var(--surface)", border: "1px solid var(--border)", borderRadius: 8, fontSize: 12, color: "var(--text)" };

export default function DashboardPage({ dash, reasonLabels, onOpenRun, user }) {
  const tech = useTech();
  const mine = dash?.scope === "mine" || user?.role === "clerk";
  if (!dash) return <Empty title="Loading…" />;
  const C = { success: cssVar("--success"), warning: cssVar("--warning"), danger: cssVar("--danger"), info: cssVar("--info"),
    brand: cssVar("--brand"), border: cssVar("--border"), muted: cssVar("--muted"), surface3: cssVar("--surface-3") };
  const m = dash.metrics;
  const live = dash.runs.filter((r) => !r.is_seeded_history);
  const decisionData = ORDER.map((k) => ({ key: k, name: decisionMeta(k).short, value: m.by_decision?.[k] || 0, tone: decisionMeta(k).tone }));
  const reasonData = Object.entries(m.by_reason || {}).slice(0, 8).map(([k, v]) => ({ name: tech ? k : reasonText(k), label: reasonLabels[k] || k, value: v }));

  return (
    <div className="stack" style={{ gap: 20 }}>
      <div className="page-head">
        <div>
          <h1>{mine ? "My invoices" : "Dashboard"}</h1>
          <p>{mine
            ? "The invoices you submitted and what happened to each. Held invoices are checked by the admin, who makes the final decision."
            : "Every invoice from every clerk. Click any row to replay it step by step."}</p>
        </div>
      </div>

      <div className="kpis">
        <Kpi icon={Activity} label="Invoices processed" value={m.total_runs} hint={`${compactMoney(m.total_value_processed)} total value`} />
        <Kpi icon={Gauge} label="Paid without a person" value={`${m.straight_through_rate}%`} hint={`${m.approved_count} of ${m.total_runs} invoices`} />
        <Kpi icon={Hourglass} label={mine ? "With the admin" : "Waiting for review"} value={m.pending_review_count}
          hint={`${m.held_count} held in total · ${m.admin_approved_count ?? 0} approved by admin`} />
        <Kpi icon={XOctagon} label="Rejected" value={m.rejected_count}
          hint={`duplicates & sent back${m.admin_rejected_count ? ` · ${m.admin_rejected_count} by admin` : ""}`} />
        <Kpi icon={ShieldCheck} label="Money not paid out" value={compactMoney(m.savings_protected)} hint="held or rejected (admin-approved ones excluded)" />
        <Kpi icon={Clock} label="Average time" value={ms(m.avg_processing_ms)} hint="from PDF to decision" />
      </div>

      <div className="grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(380px, 1fr))" }}>
        <Card title="Outcomes" sub="What happened to each invoice">
          {m.total_runs ? (
            <ResponsiveContainer width="100%" height={220}>
              <BarChart data={decisionData} layout="vertical" margin={{ left: 10, right: 20 }}>
                <CartesianGrid horizontal={false} stroke={C.border} />
                <XAxis type="number" allowDecimals={false} stroke={C.muted} fontSize={12} />
                <YAxis type="category" dataKey="name" width={130} stroke={C.muted} fontSize={12} />
                <Tooltip contentStyle={tooltipStyle} cursor={{ fill: C.surface3 }} />
                <Bar isAnimationActive={false} dataKey="value" radius={[0, 4, 4, 0]} barSize={18}>
                  {decisionData.map((d) => <Cell key={d.key} fill={C[d.tone]} />)}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          ) : <Empty title="No runs yet" />}
        </Card>
        <Card title="Most common reasons" sub="Why invoices were stopped or noted">
          {reasonData.length ? (
            <ResponsiveContainer width="100%" height={220}>
              <BarChart data={reasonData} layout="vertical" margin={{ left: 10, right: 20 }}>
                <CartesianGrid horizontal={false} stroke={C.border} />
                <XAxis type="number" allowDecimals={false} stroke={C.muted} fontSize={12} />
                <YAxis type="category" dataKey="name" width={tech ? 200 : 170} stroke={C.muted} fontSize={11} />
                <Tooltip contentStyle={tooltipStyle} cursor={{ fill: C.surface3 }} formatter={(v, _n, p) => [v, p.payload.label]} />
                <Bar isAnimationActive={false} dataKey="value" fill={C.brand} radius={[0, 4, 4, 0]} barSize={16} />
              </BarChart>
            </ResponsiveContainer>
          ) : <Empty title="No reason codes yet" />}
        </Card>
      </div>

      <Card title={mine ? "Invoices you submitted" : "All invoices"} sub={mine ? `${live.length} submitted` : `${live.length} processed · faded rows are older sample history`} pad={false}>
        {dash.runs.length ? (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr><th>When</th>{!mine && <th>Submitted by</th>}<th>File</th><th>Vendor</th><th>Invoice #</th><th className="num">Amount</th><th>PO</th><th>Outcome</th><th>Why</th><th>Reviewer</th><th className="num">Time</th></tr>
              </thead>
              <tbody>
                {dash.runs.map((r) => (
                  <tr key={r.run_id} className={r.is_seeded_history ? "" : "clickable"} style={r.is_seeded_history ? { opacity: 0.55 } : undefined}
                    onClick={() => !r.is_seeded_history && onOpenRun(r.run_id)}>
                    <td className="nowrap small">{when(r.created_at)}</td>
                    {!mine && <td className="small nowrap">{r.submitted_by || <span className="faint">—</span>}</td>}
                    <td className="small" style={{ maxWidth: 220, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={r.filename}>
                      {r.filename} {r.extraction_method !== "digital_text" && <Chip tone="info">scan</Chip>}
                    </td>
                    <td className="small">{r.vendor_name_extracted || "—"}</td>
                    <td className="mono small nowrap">{r.invoice_number || "—"}</td>
                    <td className="num">{money(r.total_amount, r.currency)}</td>
                    <td className="mono small nowrap">{r.po_number || "—"}</td>
                    <td><DecisionChip code={r.decision} /></td>
                    <td><ReasonChips codes={r.reason_codes} labels={reasonLabels} max={2} /></td>
                    <td title={r.review_note ? `Reviewer's note: ${r.review_note}` : undefined}>
                      {r.review_status === "PENDING" ? <Chip tone="warning">waiting for admin</Chip> : r.review_status === "APPROVED" ? <Chip tone="success">approved</Chip> : r.review_status === "REJECTED" ? <Chip tone="danger">rejected</Chip> : r.is_seeded_history ? <Chip>sample history</Chip> : <span className="faint">—</span>}
                      {r.reviewed_by && <div className="small muted nowrap" style={{ marginTop: 2 }}>by {r.reviewed_by}</div>}
                      {r.review_note && <div className="small faint" style={{ maxWidth: 200, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>“{r.review_note}”</div>}
                    </td>
                    <td className="num small">{ms(r.processing_ms)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <Empty icon={Wallet} title="No runs yet" />}
      </Card>
    </div>
  );
}
