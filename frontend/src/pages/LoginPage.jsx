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

export default function LoginPage({ portal, onSignedIn }) {
  const [mode, setMode] = useState("login"); // login | signup
  const [form, setForm] = useState({ name: "", username: "", password: "", confirm: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [cfg, setCfg] = useState(null);

  useEffect(() => { api.authConfig().then(setCfg).catch(() => setCfg(null)); }, []);

  const P = PORTALS[portal];
  const other = portal === "admin" ? "user" : "admin";
  const isAdmin = portal === "admin";
  const set = (k) => (v) => setForm((f) => ({ ...f, [k]: v }));
  const switchMode = (m) => { setMode(m); setError(null); setForm((f) => ({ ...f, password: "", confirm: "" })); };

  const validate = () => {
    const u = form.username.trim();
    if (mode === "login") return !u || !form.password ? "Enter your username and password." : null;
    if (form.name.trim().length < 2) return "Enter your full name.";
    if (!/^[A-Za-z0-9._-]{3,32}$/.test(u)) return "Username: 3–32 characters, letters, numbers, dot, dash or underscore.";
    if (form.password.length < 8) return "Password must be at least 8 characters.";
    if (form.password !== form.confirm) return "The two passwords don't match.";
    return null;
  };

  const submit = async (e) => {
    e.preventDefault();
    const problem = validate();
    if (problem) { setError(problem); return; }
    setBusy(true);
    setError(null);
    try {
      const user = mode === "login"
        ? await api.login(form.username.trim(), form.password, portal)
        : await api.signup({ side: "user", username: form.username.trim(), display_name: form.name.trim(), password: form.password });
      onSignedIn(user);
    } catch (err) {
      setError(errText(err));
    } finally {
      setBusy(false);
    }
  };

  const demos = (cfg?.demo_accounts || []).filter((a) => a.side === portal);

  return (
    <div className="login-wrap">
      <div className="login-card card">
        <Brand />
        <div className={`portal-badge ${portal}`}><P.icon size={14} /> {P.title}</div>

        <h1 style={{ fontSize: 20, marginTop: 12 }}>{mode === "login" ? (isAdmin ? "Admin log in" : "Log in") : "Create a user account"}</h1>
        <p className="muted small" style={{ margin: "4px 0 18px" }}>{P.blurb}</p>

          <form onSubmit={submit} className="stack" style={{ gap: 12 }} noValidate>
            {mode === "signup" && (
              <div className="field">
                <label htmlFor="n">Full name</label>
                <input id="n" className="input" autoComplete="name" value={form.name} onChange={(e) => set("name")(e.target.value)} />
              </div>
            )}
            <div className="field">
              <label htmlFor="u">Username</label>
              <input id="u" className="input" autoComplete="username" autoFocus value={form.username} onChange={(e) => set("username")(e.target.value)} />
            </div>
            <div className="field">
              <label htmlFor="p">Password{mode === "signup" && <span className="muted"> (at least 8 characters)</span>}</label>
              <PasswordInput id="p" value={form.password} onChange={set("password")} autoComplete={mode === "login" ? "current-password" : "new-password"} />
            </div>
            {mode === "signup" && (
              <div className="field">
                <label htmlFor="c">Confirm password</label>
                <PasswordInput id="c" value={form.confirm} onChange={set("confirm")} autoComplete="new-password" />
              </div>
            )}
            {error && <div className="callout danger small" role="alert">{error}</div>}
            <button className="btn primary" type="submit" disabled={busy} style={{ justifyContent: "center", padding: "10px 14px" }}>
              {busy ? <Loader2 size={15} className="spin" /> : mode === "login" ? <LogIn size={15} /> : <UserPlus size={15} />}
              {mode === "login" ? " Log in" : " Create account"}
            </button>
          </form>

        <div className="small" style={{ textAlign: "center", marginTop: 14 }}>
          {isAdmin ? (
            <span className="muted"><KeyRound size={13} style={{ verticalAlign: -2 }} /> There is one admin account, and it makes the final decision on held invoices.</span>
          ) : mode === "login" ? (
            <>New here? <button type="button" className="link-btn" onClick={() => switchMode("signup")}>Sign up</button></>
          ) : (
            <>Already have an account? <button type="button" className="link-btn" onClick={() => switchMode("login")}>Log in</button></>
          )}
        </div>

        {mode === "login" && cfg?.show_demo_accounts && demos.length > 0 && (
          <div className="callout info small" style={{ marginTop: 16 }}>
            <div className="callout-title">{isAdmin ? "Admin account" : "Demo user accounts"}</div>
            <div className="stack" style={{ gap: 6, marginTop: 6 }}>
              {demos.map((a) => (
                <button key={a.username} type="button" className="demo-acct" onClick={() => setForm((f) => ({ ...f, username: a.username }))}>
                  <P.icon size={15} /> <span><b>{a.username}</b>: {a.name} ({a.role})</span>
                </button>
              ))}
            </div>
            <div style={{ marginTop: 8 }}>Click one to fill the username. The password is in the README (change it in <code>.env</code>).</div>
          </div>
        )}

        <div className="small muted" style={{ textAlign: "center", marginTop: 16, borderTop: "1px solid var(--border)", paddingTop: 12 }}>
          {isAdmin ? "Not an admin?" : "Are you an admin?"} <a className="link-btn" href={`/${other}`}>Go to the {PORTALS[other].title} →</a>
        </div>
      </div>
    </div>
  );
}
