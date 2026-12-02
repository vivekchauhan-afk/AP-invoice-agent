import { createContext, useContext } from "react";

/** Global "Show technical details" switch. Off = plain-language view for an AP manager;
 *  On = rule IDs, model names, raw JSON, LLM reasoning, scores — for the engineering conversation. */
export const TechContext = createContext(false);
export const useTech = () => useContext(TechContext);

export const store = {
  get: (k) => { try { return localStorage.getItem(k); } catch { return null; } },
  set: (k, v) => { try { localStorage.setItem(k, v); } catch { /* private mode / blocked storage */ } },
};
