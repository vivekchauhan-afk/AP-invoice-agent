import { useEffect, useState } from "react";
import { api } from "../api.js";
import { money } from "../format.js";
import { Card, Chip, Empty } from "../components/UI.jsx";

const mask = (a) => (a ? `••••${String(a).slice(-4)}` : "—");

export default function LedgerPage({ refreshKey, notify }) {
  const [data, setData] = useState(null);
  useEffect(() => { api.ledger().then(setData).catch((e) => notify(e.message)); }, [refreshKey]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!data) return <Empty title="Loading…" />;

  return (
    <div className="stack" style={{ gap: 20 }}>
      <div className="page-head">
        <div>
          <h1>Procurement system</h1>
          <p>The other side of the match: approved vendors (with verified bank accounts) and purchase orders. Balances update live as invoices are approved.</p>
        </div>
      </div>

      <Card title="Purchase orders" sub={`${data.purchase_orders.length} POs`} pad={false}>
        <div className="table-wrap">
          <table className="table">
            <thead><tr><th>PO</th><th>Vendor</th><th>Description</th><th>Project</th><th className="num">PO total</th><th>Invoiced</th><th className="num">Remaining</th><th>Split billing</th><th>Status</th><th>Buyer</th></tr></thead>
            <tbody>
              {data.purchase_orders.map((p) => {
                const used = p.total_amount ? Math.min(100, (p.invoiced_to_date / p.total_amount) * 100) : 0;
                return (
                  <tr key={p.po_number}>
                    <td className="mono nowrap" style={{ fontWeight: 600 }}>{p.po_number}</td>
                    <td className="small">{p.vendor_name}</td>
                    <td className="small" style={{ maxWidth: 300 }}>{p.description}</td>
                    <td className="mono small">{p.project_code}</td>
                    <td className="num">{money(p.total_amount, p.currency)}</td>
                    <td><div className="util"><div className="bar"><div className={used >= 99 ? "full" : ""} style={{ width: `${used}%` }} /></div><span className="small muted nowrap">{used.toFixed(0)}%</span></div></td>
                    <td className="num">{money(p.remaining_balance, p.currency)}</td>
                    <td>{p.allow_split_billing ? <Chip tone="info">allowed</Chip> : <Chip>single</Chip>}</td>
                    <td><Chip tone={p.status === "OPEN" ? "success" : p.status === "CLOSED" ? "" : "warning"}>{p.status.toLowerCase().replace("_", " ")}</Chip></td>
                    <td className="small">{p.buyer_name}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Card>

      <Card title="Vendor master" sub="Approved vendors, aliases and verified remit-to accounts" pad={false}>
        <div className="table-wrap">
          <table className="table">
            <thead><tr><th>ID</th><th>Legal name</th><th>Aliases</th><th>Tax ID</th><th>Status</th><th>Terms</th><th>Verified bank account</th></tr></thead>
            <tbody>
              {data.vendors.map((v) => (
                <tr key={v.vendor_id}>
                  <td className="mono">{v.vendor_id}</td>
                  <td style={{ fontWeight: 600 }}>{v.legal_name}</td>
                  <td className="small muted">{v.aliases.join(", ")}</td>
                  <td className="mono small">{v.tax_id}</td>
                  <td><Chip tone={v.approval_status === "APPROVED" ? "success" : "warning"}>{v.approval_status.toLowerCase().replace("_", " ")}</Chip></td>
                  <td className="small">{v.payment_terms}</td>
                  <td className="small">{v.bank_name ? <>{v.bank_name} <span className="mono">{mask(v.bank_account)}</span></> : <span className="faint">not on file</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}
