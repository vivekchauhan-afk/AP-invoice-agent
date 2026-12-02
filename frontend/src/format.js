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

export const DECISIONS = {
  AUTO_APPROVE: { label: "Auto-approved", short: "Paid automatically", headline: "Safe to pay", sub: "Every check passed — queued for payment.", tone: "success", icon: CheckCircle2 },
  APPROVE_WITH_NOTE: { label: "Approved with audit note", short: "Paid with a note", headline: "Safe to pay — with a note", sub: "Payable. Something worth noting for the audit trail.", tone: "success", icon: ShieldCheck },
  HOLD_FOR_REVIEW: { label: "Held for human review", short: "Needs review", headline: "Needs your review", sub: "Not paid. A person should look at this first.", tone: "warning", icon: AlertTriangle },
  REJECT_DUPLICATE: { label: "Rejected — duplicate", short: "Duplicate", headline: "Don't pay — already billed", sub: "We have already received this invoice.", tone: "danger", icon: CopyX },
  REJECT_INCOMPLETE: { label: "Rejected — return to vendor", short: "Sent back", headline: "Don't pay — send it back", sub: "This document can't be paid as it is.", tone: "danger", icon: Ban },
};

/** Plain-English short labels for reason codes (full labels come from the API). */
export const REASON_TEXT = {
  DUPLICATE_CONFIRMED: "Already received",
  DUPLICATE_SUSPECTED: "Possible duplicate",
  MISSING_MANDATORY_FIELDS: "Missing invoice # / date",
  MATH_ERROR: "Totals don't add up",
  EXTRACTION_FAILED: "AI couldn't read it",
  PROMPT_INJECTION: "Hidden instructions to the AI",
  HIDDEN_TEXT: "Invisible text in PDF",
  HIDDEN_TEXT_PRESENT: "Invisible text in PDF",
  UNGROUNDED_CRITICAL_FIELD: "Value not on the PDF",
  BANK_DETAILS_CHANGED: "Bank account changed",
  VENDOR_NOT_APPROVED: "Vendor not approved",
  PO_NOT_FOUND: "No matching PO",
  PO_AMBIGUOUS: "Several POs could match",
  PO_VENDOR_OR_CURRENCY_MISMATCH: "PO vendor/currency mismatch",
  OVER_TOLERANCE: "Over-billed vs PO",
  OVER_AUTHORITY_LIMIT: "Above approval limit",
  WITHIN_TOLERANCE_VARIANCE: "Small, allowed difference",
  PARTIAL_INVOICE: "Partial invoice",
  IMPLIED_PO: "PO inferred",
  SCANNED_DOCUMENT: "Scanned document",
  FUZZY_VENDOR_MATCH: "Vendor name matched loosely",
  EMBEDDED_TAX: "Tax included in prices",
  MINOR_FIELD_UNVERIFIED: "Minor value unverified",
  NOT_AN_INVOICE: "Not an invoice",
  DOCUMENT_TYPE_UNCERTAIN: "Unclear document type",
  CREDIT_NOTE: "Credit note",
  UNREADABLE_DOCUMENT: "Unreadable file",
  SYSTEM_ERROR: "Processing error",
};
export const reasonText = (code) => REASON_TEXT[code] || code.toLowerCase().replaceAll("_", " ");

/** Turn transport / API errors into something an AP clerk can act on. */
export const friendlyError = (msg = "") => {
  const m = String(msg);
  if (/429|rate.?limit/i.test(m)) return "The AI service is busy right now. Wait ~30 seconds and try again.";
  if (/Failed to fetch|NetworkError|ECONNREFUSED|Load failed/i.test(m)) return "Can't reach the server. Check your internet connection and try again (running locally? make sure `python run.py` is still running).";
  if (/not a valid PDF|Only PDF/i.test(m)) return "That file isn't a PDF. Please choose a PDF invoice.";
  if (/413|exceeds/i.test(m)) return "That file is too large (max 15 MB).";
  if (/GROQ_API_KEY/i.test(m)) return "The AI key isn't configured. Add GROQ_API_KEY to .env (or to the hosting site's secrets) and restart.";
  if (/^403: Request blocked/i.test(m)) return "That action was blocked for safety. Reload the page and try again.";
  return m;
};

export const ago = (iso) => {
  if (!iso) return "";
  const mins = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000));
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins} min`;
  const h = Math.round(mins / 60);
  return h < 48 ? `${h} h` : `${Math.round(h / 24)} days`;
};

export const decisionMeta = (code) => DECISIONS[code] || { label: code, short: code, tone: "info", icon: AlertTriangle };

export const statusTone = { passed: "success", warning: "warning", failed: "danger", running: "brand", skipped: "" };

/** Resolve a CSS custom property to a concrete color (SVG presentation attributes can't use var()). */
export const cssVar = (name, fallback = "#888") => {
  if (typeof window === "undefined") return fallback;
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return v || fallback;
};
