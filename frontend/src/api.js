// Thin API client. Pipeline runs stream Server-Sent Events over a POST (fetch + ReadableStream),
// because the browser EventSource API cannot POST a file.

/** Which portal this page is: http://host/user → "user", http://host/admin → "admin", anything else → null (chooser).
 *  Every request says so in X-Portal, and the server reads that portal's own session cookie. */
export const PORTAL = (() => {
  const seg = window.location.pathname.replace(/^\/+/, "").split("/")[0].toLowerCase();
  return seg === "admin" || seg === "user" ? seg : null;
})();
const PORTAL_HEADERS = PORTAL ? { "X-Portal": PORTAL } : {};

/** Fired when the server says the session is missing/expired, so the app can show the sign-in screen. */
export const AUTH_EXPIRED = "auth:expired";
const signalExpired = (url) => {
  if (!url.startsWith("/api/auth/")) window.dispatchEvent(new Event(AUTH_EXPIRED));
};

async function json(url, opts = {}) {
  const res = await fetch(url, { headers: { "Content-Type": "application/json", ...PORTAL_HEADERS }, credentials: "same-origin", ...opts });
  if (res.status === 401) signalExpired(url);
  if (!res.ok) throw new Error(`${res.status}: ${await errorDetail(res)}`);
  return res.json();
}

/** Readable error text. FastAPI validation errors (422) come as a list of {loc, msg} objects. */
async function errorDetail(res) {
  try {
    const detail = (await res.json()).detail;
    if (Array.isArray(detail)) {
      return detail.map((d) => `${(d.loc || []).filter((p) => p !== "body").join(" › ") || "input"}: ${d.msg}`).join("; ");
    }
    return detail || res.statusText;
  } catch {
    return res.statusText;
  }
}

export const api = {
  authConfig: () => json("/api/auth/config"),
  me: () => json("/api/auth/me"),
  login: (username, password, side) => json("/api/auth/login", { method: "POST", body: JSON.stringify({ username, password, side }) }),
  signup: (body) => json("/api/auth/signup", { method: "POST", body: JSON.stringify(body) }),
  logout: () => json("/api/auth/logout", { method: "POST" }),
  health: () => json("/api/health"),
  dashboard: () => json("/api/dashboard"),
  ledger: () => json("/api/ledger"),
  run: (id) => json(`/api/runs/${encodeURIComponent(id)}`),
  reviewQueue: () => json("/api/review-queue"),
  review: (id, body) => json(`/api/runs/${encodeURIComponent(id)}/review`, { method: "POST", body: JSON.stringify(body) }),
  rules: () => json("/api/settings/rules"),
  saveRules: (body) => json("/api/settings/rules", { method: "PUT", body: JSON.stringify(body) }),
  reset: () => json("/api/demo/reset", { method: "POST" }),
  evalGet: () => json("/api/eval"),
  evalRun: () => json("/api/eval/run", { method: "POST" }),
};

/** Open a (signed-in) PDF in a new tab. Fetched with this page's session and shown as a blob, so it also works when
 *  the app is embedded in another site's frame (a plain new-tab link wouldn't carry the embedded session). */
export async function openPdf(url) {
  const tab = window.open("", "_blank"); // open synchronously so popup blockers allow it
  try {
    const res = await fetch(url, { headers: PORTAL_HEADERS, credentials: "same-origin" });
    if (!res.ok) throw new Error(`${res.status}`);
    const blobUrl = URL.createObjectURL(await res.blob());
    if (tab) tab.location.href = blobUrl;
    else window.location.assign(blobUrl);
    setTimeout(() => URL.revokeObjectURL(blobUrl), 60_000);
  } catch {
    if (tab) tab.close();
    window.alert("Couldn't open the PDF. Please sign in again and retry.");
  }
}

/** Stream a pipeline run. onEvent(type, data) is called for run_started | stage | completed | pipeline_error. */
export async function streamRun({ sample, file, model, effort }, onEvent, signal) {
  let res;
  if (file) {
    const fd = new FormData();
    fd.append("file", file);
    if (model) fd.append("model", model);
    if (effort) fd.append("reasoning_effort", effort);
    res = await fetch("/api/process/upload", { method: "POST", body: fd, signal, headers: PORTAL_HEADERS });
  } else {
    res = await fetch("/api/process/sample", {
      method: "POST",
      headers: { "Content-Type": "application/json", ...PORTAL_HEADERS },
      body: JSON.stringify({ filename: sample, model, reasoning_effort: effort }),
      signal,
    });
  }
  if (res.status === 401) signalExpired("/api/process");
  if (!res.ok || !res.body) throw new Error(`${res.status}: ${await errorDetail(res)}`);
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let idx;
    while ((idx = buffer.indexOf("\n\n")) >= 0) {
      const block = buffer.slice(0, idx);
      buffer = buffer.slice(idx + 2);
      let type = "message";
      const data = [];
      for (const line of block.split("\n")) {
        if (line.startsWith("event:")) type = line.slice(6).trim();
        else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
      }
      if (data.length) {
        try { onEvent(type, JSON.parse(data.join("\n"))); } catch (e) { console.error("bad SSE payload", e); }
      }
    }
  }
}
