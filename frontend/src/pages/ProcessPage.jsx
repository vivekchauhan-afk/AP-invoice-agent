import { useEffect, useRef, useState } from "react";
import { ChevronDown, Eye, FileUp, ListChecks, Play, UploadCloud } from "lucide-react";
import RunView from "../components/RunView.jsx";
import { decisionMeta } from "../format.js";
import { useTech } from "../prefs.js";
import { Chip } from "../components/UI.jsx";

const TONE_BORDER = { success: "var(--success)", warning: "var(--warning)", danger: "var(--danger)" };

function HowItWorks() {
  const steps = [
    [FileUp, "1. Pick an invoice", "Choose a prepared example below, or upload any invoice PDF."],
    [Eye, "2. Watch every check", "Ten checks run live — reading, fraud signals, totals, purchase order, duplicates."],
    [ListChecks, "3. Get a clear decision", "Pay, pay with a note, send to a person, or reject — always with the reason."],
  ];
  return (
    <div className="grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 12 }}>
      {steps.map(([Icon, title, text]) => (
        <div key={title} className="card card-pad row-flex" style={{ alignItems: "flex-start", flexWrap: "nowrap", gap: 12 }}>
          <div className="brand-mark" style={{ width: 32, height: 32, flex: "none" }}><Icon size={16} /></div>
          <div><div style={{ fontWeight: 600 }}>{title}</div><div className="small muted">{text}</div></div>
        </div>
      ))}
    </div>
  );
}

