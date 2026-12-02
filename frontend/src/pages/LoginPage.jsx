import { useEffect, useState } from "react";
import { ArrowRight, Eye, EyeOff, KeyRound, Loader2, LogIn, ShieldCheck, UserPlus, UserRound, Zap } from "lucide-react";
import { api } from "../api.js";

/** Two portals, each at its own address:
 *    /user   → AP Clerks: upload invoices, follow what happens to their own. Sign-up is open.
 *    /admin  → the ONE admin account: final approve/reject on held invoices, sees everything. No admin sign-up.
 *  The server enforces the split (a user account can't sign in on /admin); this page just makes it obvious. */
export const PORTALS = {
  user: {
    label: "User", title: "User portal", icon: UserRound,
    blurb: "Upload invoices and follow what happens to each one.",
  },
  admin: {
    label: "Admin", title: "Admin portal", icon: ShieldCheck,
    blurb: "Review invoices that are on hold, and see every invoice.",
  },
};

const errText = (err) => {
  const msg = String(err?.message || "");
  const m = msg.match(/^(\d{3}):\s*(.*)$/s);
  if (!m) return "Can't reach the server. Check your connection and try again.";
  const [, code, detail] = m;
  if (code === "401") return "Wrong username or password.";
  if (code === "422") return "Please check the form: some fields aren't valid.";
  return detail;
};

function Brand() {
  return (
    <div className="brand" style={{ padding: 0, marginBottom: 18 }}>
      <div className="brand-mark"><Zap size={18} /></div>
      <div><div className="brand-name">AP Invoice Agent</div><div className="brand-sub">PDF → reasoned decision</div></div>
    </div>
  );
}

/** http://127.0.0.1:8000/ : pick a portal. */
export function PortalChooser() {
  return (
    <div className="login-wrap">
      <div className="login-card card">
        <Brand />
        <h1 style={{ fontSize: 20 }}>Choose your portal</h1>
        <p className="muted small" style={{ margin: "4px 0 18px" }}>Each portal has its own login, so you can keep one tab of each open.</p>
        <div className="stack" style={{ gap: 10 }}>
          {Object.entries(PORTALS).map(([key, p]) => (
            <a key={key} href={`/${key}`} className={`portal-link ${key}`}>
              <p.icon size={20} />
              <span style={{ flex: 1 }}><b>{p.title}</b><br /><span className="muted small">{p.blurb}</span><br /><span className="mono small faint">/{key}</span></span>
              <ArrowRight size={16} />
            </a>
          ))}
        </div>
      </div>
    </div>
  );
}

function PasswordInput({ id, value, onChange, autoComplete }) {
  const [show, setShow] = useState(false);
  return (
    <div style={{ position: "relative" }}>
      <input id={id} className="input" type={show ? "text" : "password"} autoComplete={autoComplete} value={value}
        onChange={(e) => onChange(e.target.value)} style={{ paddingRight: 38 }} />
      <button type="button" className="btn ghost sm" onClick={() => setShow(!show)} aria-label={show ? "Hide password" : "Show password"}
        style={{ position: "absolute", right: 2, top: 1, padding: "5px 8px" }}>
        {show ? <EyeOff size={15} /> : <Eye size={15} />}
      </button>
    </div>
  );
}

