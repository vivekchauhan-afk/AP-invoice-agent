import { useEffect, useMemo, useState } from "react";
import { ExternalLink, FileText, Loader2, XCircle } from "lucide-react";
import { openPdf } from "../api.js";
import { friendlyError, ms } from "../format.js";
import { useTech } from "../prefs.js";
import DecisionBanner from "./DecisionBanner.jsx";
import StageDetail from "./StageDetail.jsx";
import StageTimeline from "./StageTimeline.jsx";
import { Chip } from "./UI.jsx";

function Elapsed({ startedAt, done, finalMs }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (done) return undefined;
    const t = setInterval(() => setNow(Date.now()), 100);
    return () => clearInterval(t);
  }, [done]);
  if (done && finalMs != null) return <span className="mono">{ms(finalMs)}</span>;
  if (!startedAt) return null;
  return <span className="mono">{((now - startedAt) / 1000).toFixed(1)} s</span>;
}

