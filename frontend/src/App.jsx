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

