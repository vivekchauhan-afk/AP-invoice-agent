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

