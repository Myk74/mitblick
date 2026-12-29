// Small helpers: elements, requests, messages, Markdown.

/** h("button.main", { onclick }, "Text", node, ...) */
export function h(name, props, ...children) {
  if (props === null || typeof props !== "object" || props instanceof Node || Array.isArray(props)) {
    children.unshift(props);
    props = {};
  }
  const [tag, ...classes] = name.split(".");
  const el = document.createElement(tag || "div");
  if (classes.length) el.className = classes.join(" ");
  for (const [k, v] of Object.entries(props)) {
    if (v === undefined || v === null || v === false) continue;
    if (k in el && !k.startsWith("aria") && k !== "role") el[k] = v;
    else el.setAttribute(k, v === true ? "true" : v);
  }
  el.append(...children.flat(3).filter((c) => c !== null && c !== undefined && c !== false));
  return el;
}

export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

export async function api(method, path, body, options = {}) {
  let r;
  try {
    const raw = body instanceof Blob;
    r = await fetch("/api" + path, { method, body: body === undefined || raw ? body : JSON.stringify(body), headers: body === undefined || raw ? {} : { "Content-Type": "application/json" }, ...options });
  } catch {
    throw new ApiError("Mitblick ist nicht erreichbar. Läuft der Docker-Container?", 0);
  }
  const data = await r.json().catch(() => null);
  if (r.ok) return data;
  if (r.status === 401 && path !== "/login") dispatchEvent(new Event("signedout")); // the page then asks to sign in, without loading anew
  throw new ApiError(typeof data?.detail === "string" ? data.detail : `Das hat nicht geklappt (${r.status}).`, r.status);
}

export function toast(text, bad = false) {
  const el = h(bad ? "div.toast.bad" : "div.toast", h("span", text), h("button", { onclick: () => el.remove(), "aria-label": "Meldung schließen" }, "✕"));
  document.getElementById("toasts").append(el);
  setTimeout(() => el.remove(), bad ? 12000 : 7000);
}

/** Runs what a button does: the button rests meanwhile, a failure is told. */
export const doing = (fn) => async (e) => {
  const el = e?.currentTarget;
  e?.preventDefault?.();
  const button = el instanceof HTMLFormElement ? el.querySelector("button:not([type=button])") : el;
  if (button) button.disabled = true;
  try {
    await fn(e);
  } catch (err) {
    toast(err.message || String(err), true);
  } finally {
    if (button) button.disabled = false;
  }
};

export function clock(ms) {
  const s = Math.max(0, Math.floor(ms / 1000));
  const two = (n) => String(n).padStart(2, "0");
  return s >= 3600 ? `${Math.floor(s / 3600)}:${two(Math.floor(s / 60) % 60)}:${two(s % 60)}` : `${Math.floor(s / 60)}:${two(s % 60)}`;
}
export const when = (ms) => new Date(ms).toLocaleString("de-DE", { day: "numeric", month: "long", year: "numeric", hour: "2-digit", minute: "2-digit" });
export const size = (n) => (n >= 1e9 ? `${(n / 1e9).toLocaleString("de-DE", { maximumFractionDigits: 1 })} GB` : `${Math.round(n / 1e6).toLocaleString("de-DE")} MB`);

const WHO = { you: "Ich", them: "Andere", room: "Raum", file: "" };
/** What a voice is called: its given name, else „Person 2“, else its channel. */
export function speaker(key, names = {}) {
  const [base, number] = key.split("-");
  return names[key] ?? (number ? `Person ${number}` : WHO[base] ?? "");
}

function inline(text) {
  return text.split(/(\*\*[^*]+\*\*|`[^`]+`|_[^_\s][^_]*_(?!\w)|\*[^*\s][^*]*\*)/).map((p) => {
    if (/^\*\*.+\*\*$/.test(p)) return h("strong", p.slice(2, -2));
    if (/^`.+`$/.test(p)) return h("code", p.slice(1, -1));
    if (/^([_*]).+\1$/.test(p)) return h("em", p.slice(1, -1));
    return p;
  });
}

/** The few Markdown forms the AI uses, built as elements, so nothing in an answer can become code. */
export function markdown(text) {
  const out = h("div.md");
  let list = null;
  for (const line of text.split("\n")) {
    const item = /^\s*(?:[-*•]|(\d+)[.)])\s+(.*)/.exec(line);
    const head = /^#{1,6}\s+(.*)/.exec(line);
    if (item) {
      const tag = item[1] ? "ol" : "ul";
      if (list?.localName !== tag) out.append((list = h(tag)));
      list.append(h("li", inline(item[2])));
    } else if (line.trim()) {
      list = null;
      out.append(head ? h("h3", inline(head[1])) : h("p", inline(line)));
    }
  }
  return out;
}
