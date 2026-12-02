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

