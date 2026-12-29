import { api, clock, doing, h, toast } from "./ui.js";
import { current } from "./recorder.js";
import * as pages from "./pages.js";

const main = document.getElementById("main");
const side = document.getElementById("side");
let state = null;
let shown = null;
let timer = 0;
const tabs = {};

// ── The list on the left ──────────────────────────────────────────────────────────────────────────

const account = h("div.account");
const search = h("input", { type: "search", placeholder: "Suchen", "aria-label": "Meetings durchsuchen", oninput: () => { clearTimeout(search.wait); search.wait = setTimeout(list, 250); } });
const nav = h("nav", { "aria-label": "Meetings" });
const brand = () => h("a.brand", { href: "#/" }, h("img", { src: "icon.svg", alt: "" }), "Mitblick");
side.append(h("header", brand(), h("button.main", { onclick: () => (location.hash = "/") }, "Neues Meeting"), search), nav,
  h("footer", [["fragen", "Alle Meetings fragen"], ["themen", "Themen und Unterlagen"], ["aufgaben", "Aufgaben"], ["statistik", "Statistik"], ["einstellungen", "Einstellungen"]].map(([to, text]) => h("a", { href: `#/${to}` }, text)), account));


// On a phone the list is a drawer behind the menu button.
const opener = h("button", { "aria-expanded": "false", "aria-controls": "side", onclick: () => menu(!document.body.classList.contains("menu")) }, "Menü");
const shade = h("div.shade", { onclick: () => menu(false) });
document.getElementById("top").append(brand(), opener);
document.body.append(shade);
function menu(open) {
  document.body.classList.toggle("menu", open);
  opener.setAttribute("aria-expanded", open);
  opener.textContent = open ? "Schließen" : "Menü";
}
side.addEventListener("click", (e) => { if (e.target.closest("a, header button")) menu(false); });
addEventListener("keydown", (e) => { if (e.key === "Escape" && document.body.classList.contains("menu")) { menu(false); opener.focus(); } });

function paintAccount(user) {
  account.replaceChildren(h("a.name", { href: "#/konto", title: `Konto von ${user.name}` }, user.name), h("button.plain.small", { onclick: doing(async () => {
    if (current) throw new Error("Bitte beenden Sie zuerst das laufende Meeting.");
    await api("POST", "/logout");
    nav.replaceChildren();
    search.value = "";
    history.replaceState(null, "", "#/");
    show();
  }) }, "Abmelden"));
}

const STATUS = { live: "Läuft", working: "Wird fertiggestellt", transcribing: "Wird mitgeschrieben" };
let asked = 0;
async function list() {
  clearTimeout(list.wait);
  if (side.hidden) return;
  const mine = ++asked;
  const found = await api("GET", `/meetings?q=${encodeURIComponent(search.value)}`).catch(() => null);
  if (!found || mine !== asked) return;
  let day = "";
  nav.replaceChildren(...found.flatMap((m) => {
    const d = new Date(m.started_at).toLocaleDateString("de-DE", { weekday: "short", day: "numeric", month: "long" });
    const head = d === day ? [] : [h("p.day", (day = d))];
    return [...head, h("a", { href: `#/meeting/${m.id}` }, h("b", m.title),
      h("span.small.muted.num", STATUS[m.status] ?? `${clock(m.duration_ms)}${m.media_kind === "video" ? " · Video" : ""}${m.open_tasks ? ` · ${m.open_tasks} offen` : ""}`), m.found && h("span.small.muted.found", m.found))];
  }));
  if (found.some((m) => m.status !== "done")) list.wait = setTimeout(list, 3000);
  if (!found.length) nav.append(h("p.muted.small.day", search.value ? "Nichts gefunden." : "Ihre Meetings erscheinen hier."));
  light();
}
function light() {
  for (const a of side.querySelectorAll("nav a, footer a")) a.getAttribute("href") === (location.hash || "#/") ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current");
}

// ── Pages ─────────────────────────────────────────────────────────────────────────────────────────

let turn = 0;
async function show(fresh = true, polled = false) {
  clearTimeout(timer);
  const mine = ++turn;
  const [, page, id] = location.hash.split("/");
  try {
    state = await api("GET", "/state");
    if (mine !== turn) return;
    side.hidden = !state.user || state.user.must_change;
    if (side.hidden) {
      menu(false);
      shown?.close?.();
      shown = null;
      return main.replaceChildren(state.setup ? pages.setup(state) : state.login ? pages.login() : pages.firstPassword());
    }
    paintAccount(state.user);
    let el;
    let again = 0;
    if (page === "meeting" && id) {
      const data = await api("GET", `/meetings/${id}`);
      if (current?.meeting?.id === id) el = pages.live(data, state, () => { list(); show(); });
      else {
        if (tabs.id !== id) Object.assign(tabs, { id, open: "", edit: false });
        el = pages.detail(data, state, refresh, tabs, await api("GET", "/topics"));
        if (data.meeting.status !== "done" || data.busy) again = 2000;
      }
    } else if (page === "fragen") el = pages.askAll(state, await api("GET", "/asks"), await api("GET", "/topics"));
    else if (page === "themen") el = pages.topicList(await api("GET", "/topics"), await api("GET", "/files"), refresh);
    else if (page === "thema" && id) el = pages.topicPage(await api("GET", `/topics/${id}`), state, refresh);
    else if (page === "statistik") el = pages.stats(await api("GET", "/stats"));
    else if (page === "aufgaben") el = pages.tasks(await api("GET", "/tasks"));
    else if (page === "einstellungen") el = pages.settings(await api("GET", "/settings"), refresh);
    else if (page === "konto") el = pages.account(state.user, state.user.admin ? await api("GET", "/users") : null, refresh);
    else {
      el = pages.home(state, refresh, { topics: await api("GET", "/topics"), files: await api("GET", "/files") });
      timer = setTimeout(follow, 1500, el);
    }
    if (mine !== turn) return;
    shown?.close?.();
    shown = el;
    const top = main.scrollTop;
    // While something is awaited the page is drawn anew; what the person is typing must not be lost.
    const typing = polled && main.contains(document.activeElement) && /INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName);
    if (!typing) {
      main.replaceChildren(el);
      if (fresh) main.focus({ preventScroll: true });
      main.scrollTop = fresh ? 0 : top;
    } else again ||= 1500;
    light();
    if (again) timer = setTimeout(() => show(false, true), again);
  } catch (err) {
    if (mine !== turn) return;
    if (err.status === 404) return (location.hash = "/");
    toast(err.message, true);
    timer = setTimeout(() => show(false, true), 5000);
  }
}
/** While the speech model is being loaded only its message changes, not the page. */
async function follow(el) {
  if (shown !== el) return;
  const now = await api("GET", "/state").catch(() => null);
  if (shown !== el) return;
  if (now?.speech) el.follow((state = now).speech);
  if (!now || ["loading", "downloading"].includes(now.speech?.status)) timer = setTimeout(follow, 1500, el);
}
function refresh() {
  list();
  show(false);
}

addEventListener("hashchange", () => { menu(false); show(); });
addEventListener("signedin", () => show().then(list));
addEventListener("signedout", () => { if (!side.hidden) show(); });
side.hidden = true; // until it is known who is here
show().then(list);
