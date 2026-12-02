import { useCallback, useEffect, useState } from "react";
import {
  ClipboardCheck, Code2, Database, FlaskConical, LayoutDashboard, Loader2, LogOut, Moon, Settings2, Sun, Workflow, Zap,
} from "lucide-react";
import { AUTH_EXPIRED, PORTAL, api, streamRun } from "./api.js";
import { friendlyError } from "./format.js";
import { TechContext, store } from "./prefs.js";
import LoginPage, { PortalChooser } from "./pages/LoginPage.jsx";
import ProcessPage from "./pages/ProcessPage.jsx";
import DashboardPage from "./pages/DashboardPage.jsx";
import ReviewPage from "./pages/ReviewPage.jsx";
import LedgerPage from "./pages/LedgerPage.jsx";
import EvalPage from "./pages/EvalPage.jsx";
import RulesPage from "./pages/RulesPage.jsx";

// Each role gets its own navigation. The server enforces the same split — this only hides what you can't use.
const NAV = {
  clerk: [
    ["process", "Process invoice", Workflow],
    ["dashboard", "My invoices", LayoutDashboard],
    ["ledger", "Vendors & POs", Database],
  ],
  reviewer: [
    ["process", "Process invoice", Workflow],
    ["dashboard", "Dashboard", LayoutDashboard],
    ["review", "Review queue", ClipboardCheck],
    ["ledger", "Vendors & POs", Database],
    ["eval", "Test results", FlaskConical],
    ["rules", "Rules & limits", Settings2],
  ],
};

const readHash = (nav) => {
  const h = window.location.hash.replace(/^#\/?/, "").split("?")[0];
  return nav.some(([k]) => k === h) ? h : "process";
};
const hashParam = (name) => new URLSearchParams(window.location.hash.split("?")[1] || "").get(name);

const pdfUrlFor = (doc, sample) => {
  if (sample) return `/api/samples/${encodeURIComponent(sample)}`;
  if (!doc?.filename) return null;
  return /samples/i.test(doc.file_path || "") ? `/api/samples/${encodeURIComponent(doc.filename)}` : `/api/uploads/${encodeURIComponent(doc.filename)}`;
};

const initials = (name = "") => name.split(/\s+/).filter(Boolean).slice(0, 2).map((p) => p[0].toUpperCase()).join("") || "?";

/** Top level: who is signed in? → sign-in screen, or the workspace for that role. */
export default function App() {
  const [user, setUser] = useState(undefined); // undefined = checking, null = signed out
  const [notice, setNotice] = useState(null);
  const [theme, setTheme] = useState(store.get("theme") || "auto");

  useEffect(() => {
    if (theme === "auto") delete document.documentElement.dataset.theme;
    else document.documentElement.dataset.theme = theme;
    store.set("theme", theme);
  }, [theme]);

  useEffect(() => {
    if (!PORTAL) { setUser(null); return undefined; }
    api.me().then(setUser).catch(() => setUser(null));
    const onExpired = () => {
      setUser((u) => {
        if (u) setNotice("Your session ended — please sign in again.");
        return null;
      });
    };
    window.addEventListener(AUTH_EXPIRED, onExpired);
    return () => window.removeEventListener(AUTH_EXPIRED, onExpired);
  }, []);

  const signOut = async () => {
    try { await api.logout(); } catch { /* already signed out */ }
    window.location.hash = "";
    setNotice("You've been logged out.");
    setUser(null);
  };

  if (!PORTAL) return <PortalChooser />;
  if (user === undefined) {
    return <div className="login-wrap"><Loader2 className="spin" style={{ color: "var(--brand)" }} /></div>;
  }
  if (!user) {
    return (
      <>
        {notice && <div className="toast" role="status">{notice}</div>}
        <LoginPage portal={PORTAL} onSignedIn={(u) => { setNotice(null); setUser(u); }} />
      </>
    );
  }
  // key → switching accounts starts from a clean workspace (no leftover run from the previous user)
  return <Workspace key={user.username} user={user} onSignOut={signOut} theme={theme} setTheme={setTheme} />;
}

function Workspace({ user, onSignOut, theme, setTheme }) {
  const isReviewer = user.role === "reviewer";
  const nav = NAV[user.role] || NAV.clerk;
  const [page, setPage] = useState(readHash(nav));
  const [health, setHealth] = useState(null);
  const [dash, setDash] = useState(null);
  const [run, setRun] = useState(null);
  const [busy, setBusy] = useState(false);
  const [model, setModel] = useState("openai/gpt-oss-120b");
  const [effort, setEffort] = useState("medium");
  const [toast, setToast] = useState(null);
  const [refreshKey, setRefreshKey] = useState(0);
  const [tech, setTech] = useState(store.get("tech") === "1");
  useEffect(() => { store.set("tech", tech ? "1" : "0"); }, [tech]);

  useEffect(() => {
    const onHash = () => setPage(readHash(nav));
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, [nav]);
  const go = (p) => { window.location.hash = `/${p}`; setPage(p); };

  const notify = useCallback((msg) => {
    const text = friendlyError(msg);
    setToast(text);
    setTimeout(() => setToast((t) => (t === text ? null : t)), 4500);
  }, []);

  const refresh = useCallback(() => {
    api.dashboard().then(setDash).catch((e) => notify(`Dashboard: ${e.message}`));
    setRefreshKey((k) => k + 1);
  }, [notify]);

  useEffect(() => {
    api.health().then(setHealth).catch(() => setHealth({ status: "down" }));
    refresh();
    const linked = hashParam("run");
    if (linked) openRun(linked);
  }, [refresh]); // eslint-disable-line react-hooks/exhaustive-deps

  // Keep the list fresh, so when an admin approves/rejects a held invoice the user sees it without reloading.
  useEffect(() => {
    const t = setInterval(() => {
      if (document.visibilityState === "visible") api.dashboard().then(setDash).catch(() => {});
    }, 10000);
    return () => clearInterval(t);
  }, []);

  const defs = health?.stages || [];
  const labels = health?.reason_labels || {};

  const startRun = async ({ sample, file }) => {
    if (busy) return;
    setBusy(true);
    go("process");
    setRun({ stages: {}, result: null, error: null, startedAt: Date.now(), filename: file ? file.name : sample, runId: null, model, pdfUrl: pdfUrlFor(null, sample) });
    window.scrollTo({ top: 0, behavior: "smooth" });
    try {
      await streamRun({ sample, file, model, effort }, (type, data) => {
        setRun((prev) => {
          if (!prev) return prev;
          if (type === "run_started") return { ...prev, runId: data.run_id };
          if (type === "stage") {
            const next = { ...prev, stages: { ...prev.stages, [data.stage_key]: data } };
            if (data.stage_key === "ingest" && data.payload && !next.pdfUrl) next.pdfUrl = pdfUrlFor(data.payload);
            return next;
          }
          if (type === "completed") return { ...prev, result: data };
          if (type === "pipeline_error") return { ...prev, error: data.error };
          return prev;
        });
      });
    } catch (e) {
      setRun((prev) => (prev ? { ...prev, error: e.message } : prev));
    } finally {
      setBusy(false);
      refresh();
    }
  };

  const openRun = async (runId) => {
    try {
      const r = await api.run(runId);
      const res = { ...r.result, review_status: r.review_status, reviewed_by: r.reviewed_by, review_note: r.review_note };
      const stages = Object.fromEntries((res.stages || []).map((s) => [s.stage_key, s]));
      setRun({ stages, result: res, error: null, startedAt: null, filename: r.filename, runId: r.run_id, model: r.model_used, pdfUrl: pdfUrlFor(res.document) });
      window.location.hash = `/process?run=${encodeURIComponent(r.run_id)}`; // shareable deep link
      setPage("process");
      window.scrollTo({ top: 0 });
    } catch (e) {
      notify(String(e.message).startsWith("404") ? "That invoice isn't available to your account." : e.message);
    }
  };

  const resetDemo = async () => {
    if (!window.confirm("Reset the demo? This clears all runs, review decisions and PO balances back to the seeded state.")) return;
    try {
      await api.reset();
      setRun(null);
      refresh();
      notify("Demo data reset to the seeded baseline.");
    } catch (e) {
      notify(e.message);
    }
  };

  const pending = dash?.metrics?.pending_review_count || 0;
  const ok = health?.status === "ok" && health?.groq_configured;

  return (
    <TechContext.Provider value={tech}>
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark"><Zap size={18} /></div>
          <div><div className="brand-name">AP Invoice Agent</div><div className="brand-sub">PDF → reasoned decision</div></div>
        </div>
        {nav.map(([key, label, Icon]) => (
          <button key={key} className={`nav-item ${page === key ? "active" : ""}`} onClick={() => go(key)}>
            <Icon size={17} /> {label}
            {key === "review" && pending > 0 && <span className="count">{pending}</span>}
          </button>
        ))}
        <div className="sidebar-foot">
          <div className="user-box">
            <div className="user-avatar" aria-hidden>{initials(user.display_name)}</div>
            <div style={{ minWidth: 0, flex: 1 }}>
              <div style={{ fontWeight: 600, color: "var(--text)", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{user.display_name}</div>
              <span className={`role-pill ${user.role}`}>{user.role_label}</span>
            </div>
            <button className="btn ghost sm" onClick={onSignOut} title="Log out" aria-label="Log out" style={{ padding: 6 }}><LogOut size={15} /></button>
          </div>
          <div className="row"><span className={`dot ${ok ? "ok" : "bad"}`} /> {ok ? "AI connected" : "AI not configured (.env)"}</div>
          {tech && health?.models && (
            <div style={{ marginTop: 8, lineHeight: 1.6 }}>
              <div>Extract · <span className="mono">{health.models.extraction.replace("openai/", "")}</span></div>
              <div>Explain · <span className="mono">{health.models.explanation.replace("openai/", "")}</span></div>
              <div>Guard · <span className="mono">{health.models.guard.replace("openai/", "")}</span></div>
            </div>
          )}
          <label className="switch small" style={{ marginTop: 10 }} title="Show rule IDs, model names, raw AI output and scoring details">
            <input type="checkbox" checked={tech} onChange={(e) => setTech(e.target.checked)} />
            <Code2 size={14} /> Technical details
          </label>
          <button className="btn ghost sm" style={{ marginTop: 6, paddingLeft: 0 }}
            onClick={() => setTheme(theme === "dark" ? "light" : theme === "light" ? "auto" : "dark")}>
            {theme === "dark" ? <Moon size={14} /> : <Sun size={14} />} Theme: {theme}
          </button>
        </div>
      </aside>

      <main className="main">
        <div className="topbar">
          <div className="who">
            <div className="user-avatar" aria-hidden style={{ width: 28, height: 28, fontSize: 11.5 }}>{initials(user.display_name)}</div>
            <span><b>{user.display_name}</b> <span className="muted">· {isReviewer ? "Admin dashboard" : "User dashboard"}</span></span>
          </div>
          <button className="btn sm" onClick={onSignOut} title="Log out"><LogOut size={14} /> Log out</button>
        </div>
        {page === "process" && (
          <ProcessPage defs={defs} samples={dash?.samples || []} run={run} busy={busy} onRun={startRun}
            onGoReview={isReviewer ? () => go("review") : undefined}
            model={model} setModel={setModel} effort={effort} setEffort={setEffort} />
        )}
        {page === "dashboard" && <DashboardPage dash={dash} reasonLabels={labels} onOpenRun={openRun} user={user} />}
        {page === "review" && isReviewer && <ReviewPage labels={labels} notify={notify} onChanged={refresh} onOpenRun={openRun} user={user} />}
        {page === "ledger" && <LedgerPage refreshKey={refreshKey} notify={notify} />}
        {page === "eval" && isReviewer && <EvalPage notify={notify} />}
        {page === "rules" && isReviewer && <RulesPage notify={notify} onReset={resetDemo} />}
      </main>
      {toast && <div className="toast" role="status">{toast}</div>}
    </div>
    </TechContext.Provider>
  );
}
