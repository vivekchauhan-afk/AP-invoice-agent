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

