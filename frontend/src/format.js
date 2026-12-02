import { AlertTriangle, Ban, CheckCircle2, CopyX, ShieldCheck } from "lucide-react";

export const money = (v, cur = "USD") => {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return "—";
  try {
    return new Intl.NumberFormat("en-US", { style: "currency", currency: cur || "USD", minimumFractionDigits: 2 }).format(Number(v));
  } catch {
    return `${cur} ${Number(v).toFixed(2)}`;
  }
};

export const compactMoney = (v) =>
  v === null || v === undefined ? "—" : new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", notation: "compact", maximumFractionDigits: 1 }).format(v);

export const ms = (v) => (v === null || v === undefined ? "" : v < 1000 ? `${v} ms` : `${(v / 1000).toFixed(1)} s`);

export const when = (iso) => {
  if (!iso) return "—";
  const d = new Date(iso);
  return d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
};

export const pct = (v, digits = 0) => (v === null || v === undefined ? "—" : `${Number(v).toFixed(digits)}%`);

