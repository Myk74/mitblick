import { api, clock, doing, h, markdown, size, speaker, toast, when } from "./ui.js";
import { canRecord, canShare, current, startMeeting } from "./recorder.js";

const go = (hash) => (location.hash = hash);
const KIND = { frage: "Frage stellen", punkt: "Einbringen", luecke: "Noch offen", antwort: "Antwort" };
const back = () => h("a.back", { href: "#/" }, "‹ Übersicht");

const KINDS = [["allgemein", "Besprechung"], ["kunde", "Kundengespräch"], ["interview", "Vorstellungsgespräch"], ["einzel", "Einzelgespräch"], ["workshop", "Workshop"], ["vortrag", "Vortrag oder Vorlesung"], ["termin", "Arzt- oder Beratungstermin"]];
const LANGUAGES = ["Deutsch", "Englisch", "Ukrainisch", "Russisch", "Polnisch", "Tschechisch", "Französisch", "Spanisch", "Italienisch", "Portugiesisch", "Niederländisch", "Türkisch", "Arabisch", "Chinesisch", "Japanisch"];
const select = (value, options, props = {}) => {
  const el = h("select", props, options.map(([v, text]) => h("option", { value: v }, text)));
  el.value = value ?? "";
  return el;
};
const languages = (value, none, props) => select(value, [["", none], ...LANGUAGES.map((l) => [l, l])], props);
const topicOptions = (topics) => [["", "Kein Thema"], ...topics.map((t) => [t.id, t.name])];
const FILES = ".pdf,.docx,.pptx,.txt,.md,.csv";

/** A button that adds own documents, one after the other. */
function addFiles(topicId, after) {
  const input = h("input", { type: "file", multiple: true, accept: FILES, hidden: true, onchange: async () => {
    const chosen = [...input.files];
    input.value = "";
    button.disabled = true;
    const added = [];
    for (const f of chosen) {
      try {
        added.push(await api("POST", `/files?name=${encodeURIComponent(f.name)}${topicId ? `&topic_id=${topicId}` : ""}`, f));
      } catch (err) {
        toast(`${f.name}: ${err.message}`, true);
      }
    }
    button.disabled = false;
    if (added.length) after(added);
  } });
  const button = h("button", { type: "button", onclick: () => input.click() }, "Unterlagen hinzufügen");
  return [button, input];
}

const field = (label, input, help) => h("label.field", h("span", label), input, help && h("span.small.muted", { style: "font-weight:400" }, help));
const check = (input, title, help) => h("label.check", input, h("span", h("b", title), help && h("span.small.muted", help)));

function choices(name, legend, value, options, onchange) {
  return h("fieldset.field", h("legend", legend), h("div.choices", options.map(([v, title, help]) =>
    h("label.choice", h("input", { type: "radio", name, value: v, checked: v === value, onchange: () => onchange?.(v) }), h("span", h("b", title), h("span.small.muted", help))))));
}

// ── Start ─────────────────────────────────────────────────────────────────────────────────────────

export function home(state, refresh, { topics, files }) {
  const s = state.speech;
  const picked = (name) => form.elements[name].value;
  const keepOnline = choices("keep", "Aufnahme speichern", "video", [["video", "Video mit Ton", "Bildschirm und alle Stimmen, bis zu 0,7 GB pro Stunde"], ["audio", "Nur Ton", "Etwa 45 MB pro Stunde"], ["none", "Keine", "Nur das Transkript bleibt"]]);
  const title = h("input", { maxLength: 200, placeholder: "Zum Beispiel: Wochentermin Projekt" });
  const useAi = h("input", { type: "checkbox", checked: state.ai, disabled: !state.ai });
  const kind = select("allgemein", KINDS);
  const topic = select("", topicOptions(topics), { onchange: () => paintFiles() });
  const language = languages("", "Nicht übersetzen", { disabled: !state.ai });
  const prep = h("textarea", { rows: 4, maxLength: 20000, placeholder: "Ziel des Gesprächs, eigene Punkte, Fragen, wer teilnimmt" });
  const chosen = new Set();
  const fileList = h("div.field");
  const paintFiles = () => fileList.replaceChildren(...files.map((f) => {
    const own = f.topic_id && String(f.topic_id) === topic.value;
    return check(h("input", { type: "checkbox", checked: own || chosen.has(f.id), disabled: own, onchange: (e) => (e.target.checked ? chosen.add(f.id) : chosen.delete(f.id)) }), f.name, own ? "Gehört zum Thema und ist immer dabei" : null);
  }));
  paintFiles();
  const prepare = h("details", h("summary", "Vorbereitung, Unterlagen und Übersetzung"), h("div.inner",
    field("Vorbereitung", prep, "Die KI richtet Hinweise und Protokoll danach aus."),
    h("div.field", h("span", "Unterlagen für dieses Gespräch"), fileList, h("div.row", addFiles(null, (added) => { added.forEach((f) => { files.push(f); chosen.add(f.id); }); paintFiles(); }))),
    field("Live übersetzen", language, "Jede Zeile erscheint zusätzlich in dieser Sprache.")));
  const videoChoice = keepOnline.querySelector("[value=video]");
  const start = h("button.main", "Meeting starten");
  const help = h("p.small.muted");
  const explain = (mode) => {
    const online = mode === "online";
    videoChoice.closest("label").hidden = !online;
    if (!online && videoChoice.checked) keepOnline.querySelector("[value=audio]").checked = true;
    help.textContent = online
      ? "Im nächsten Schritt fragt der Browser, was geteilt wird. Wählen Sie den ganzen Bildschirm oder den Tab mit dem Meeting und schalten Sie dort den Ton ein. Sonst fehlen die anderen."
      : "Das Mikrofon nimmt alle im Raum auf. Legen Sie das Gerät in die Mitte.";
  };
  const form = h("form.box", { onsubmit: doing(async () => {
    const m = await startMeeting({ title: title.value, mode: picked("mode"), keep: picked("keep"), useAi: useAi.checked, kind: kind.value, topic_id: Number(topic.value) || null, prep: prep.value, file_ids: [...chosen], translate_to: useAi.checked ? language.value : "" });
    if (picked("mode") === "online" && !m.hasSound) toast("Der Ton der anderen wird nicht geteilt. Beenden Sie das Meeting und starten Sie neu mit eingeschaltetem Ton.", true);
    go(`/meeting/${m.meeting.id}`);
  }) },
    field("Titel", title, "Leer lassen, dann schlägt die KI einen vor."),
    h("div.pair", field("Art des Gesprächs", kind), field("Thema", topic)),
    choices("mode", "Gespräch", "online", [["online", "Online-Meeting", "Teams, Zoom, Meet und andere"], ["room", "Vor Ort", "Alle sitzen im selben Raum"]], explain),
    keepOnline, prepare,
    check(useAi, "KI-Hinweise und Protokoll", state.ai ? "Das Transkript geht dafür an die eingerichtete KI." : "Dafür muss ein Administrator unter „Einstellungen“ eine KI einrichten."),
    help,
    h("p.note", "Sagen Sie vor dem Start allen Bescheid und holen Sie ihr Einverständnis ein."),
    h("div.row", start));
  explain("online");
  if (!canShare()) {
    form.querySelector("[value=online]").disabled = true;
    form.querySelector("[value=room]").checked = true;
    explain("room");
  }

  const bar = h("progress", { max: 1, value: 0, hidden: true });
  const file = h("input", { type: "file", accept: "audio/*,video/*,.mkv", hidden: true, onchange: () => {
    const f = file.files[0];
    file.value = "";
    if (!f) return;
    const x = new XMLHttpRequest();
    x.open("POST", `/api/upload?name=${encodeURIComponent(f.name)}&use_ai=${useAi.checked}`);
    x.upload.onprogress = (e) => (bar.value = e.loaded / e.total);
    x.onloadend = () => {
      bar.hidden = true;
      pick.disabled = false;
      let data = null;
      try { data = JSON.parse(x.responseText); } catch { /* no answer */ }
      if (x.status !== 200) return toast(typeof data?.detail === "string" ? data.detail : "Die Datei konnte nicht hochgeladen werden.", true);
      refresh();
      go(`/meeting/${data.id}`);
    };
    bar.hidden = false;
    pick.disabled = true;
    x.send(f);
  } });
  const pick = h("button", { type: "button", onclick: () => file.click() }, "Datei auswählen");

  const bad = !canRecord();
  const progress = h("progress", { max: 1 });
  const notice = (s) => s.status === "ready" ? null : s.status === "failed"
    ? h("div.note.bad", h("p", `Die Spracherkennung konnte nicht geladen werden: ${s.error}`), h("button", { onclick: doing(async () => { await api("POST", "/speech/retry"); refresh(); }) }, "Erneut versuchen"))
    : h("div.note", h("p", s.status === "downloading" ? "Die Spracherkennung wird einmalig geladen (rund 500 MB). Danach kann es losgehen." : "Die Spracherkennung startet …"), progress);
  const speech = h("div", { hidden: true });
  let last = "";
  /** Follows the loading of the speech model without touching what is being filled in. */
  const follow = (s) => {
    progress.value = s.progress ?? 0;
    if (s.status === last) return;
    last = s.status;
    start.disabled = bad || s.status !== "ready";
    speech.replaceChildren(...[notice(s)].filter(Boolean));
    speech.hidden = !speech.children.length;
  };
  follow(s);

  const el = h("div.page",
    h("h1", "Neues Meeting"),
    bad && h("p.note.bad", window.isSecureContext ? "Dieser Browser kann nicht aufnehmen. Öffnen Sie Mitblick in Chrome oder Edge." : `Über diese Adresse (${location.origin}) erlaubt der Browser keine Aufnahme. Dafür muss Mitblick über https geöffnet werden, auf dem eigenen PC geht auch http://localhost. Fertige Aufnahmen auswerten geht auch hier.`),
    speech, form,
    h("section.box", h("div", h("h2", "Fertige Aufnahme auswerten"), h("p.muted", "Zum Beispiel eine Aufzeichnung aus Teams oder Zoom. Mitblick schreibt den Ton mit.")), h("div.row", pick, file), bar));
  el.follow = follow;
  return el;
}

// ── Shared pieces ─────────────────────────────────────────────────────────────────────────────────

const lineParts = (l, names) => [h("time", clock(l.at_ms)), h("span.who", { title: speaker(l.speaker, names) }, speaker(l.speaker, names)), h("span.text", l.text, h("span.translation", { lang: "", hidden: !l.translation }, l.translation ?? ""))];
const voiceClass = (key) => `${key.split("-")[0]}.v${(Number(key.split("-")[1] ?? 0) % 6)}`;

/** One field per voice; a changed name is stored and `after` told the names. */
function voices(id, lines, names, after) {
  const keys = [...new Set(lines.map((l) => l.speaker))].filter((k) => k !== "you" && k !== "file").sort((a, b) => a.localeCompare(b, "de", { numeric: true }));
  return keys.map((key) => h("input.voice", { value: names[key] ?? "", maxLength: 80, placeholder: speaker(key), "aria-label": `Name für ${speaker(key)}`, onchange: doing(async (e) => after(await api("PUT", `/meetings/${id}/speakers`, { key, name: e.target.value }))) }));
}

function hintCard(n) {
  return h("li.card", h("b", KIND[n.label] ?? "Hinweis", " · ", h("span.num", clock(n.at_ms))), h("p", n.text));
}

/** Questions and answers with the field to ask; `extra` gives the time and picture of a running meeting. */
function chat(id, notes, state, extra = async () => ({})) {
  const list = h("div.chat", { "aria-live": "polite" });
  const add = (n) => list.append(n.label === "frage" ? h("p.q", n.text) : h("div.a", markdown(n.text)));
  notes.filter((n) => n.kind === "chat").forEach(add);
  const input = h("input", { placeholder: state.ai ? "Frage zum Gespräch stellen" : "Für Fragen bitte zuerst eine KI einrichten", disabled: !state.ai, maxLength: 4000, "aria-label": "Frage zum Gespräch" });
  const form = h("form.row", { onsubmit: doing(async () => {
    const question = input.value.trim();
    if (!question) return;
    const wait = h("p.muted", "Die KI liest nach …");
    const asked = h("p.q", question);
    list.append(asked, wait);
    wait.scrollIntoView({ block: "nearest" });
    input.value = "";
    try {
      const [, answer] = await api("POST", `/meetings/${id}/ask`, { question, ...(await extra()) });
      add(answer);
      list.lastChild.scrollIntoView({ block: "nearest" });
    } catch (err) {
      asked.remove();
      input.value = question;
      throw err;
    } finally {
      wait.remove();
    }
  }) }, h("div.grow", input), h("button.main", { disabled: !state.ai }, "Fragen"));
  return { list, form };
}

function taskList(tasks, showMeeting) {
  if (!tasks.length) return h("p.muted", "Hier stehen noch keine Aufgaben.");
  return h("ul.tasks", tasks.map((t) => {
    const text = h("span", t.text);
    const mark = () => (text.className = t.done ? "done" : "");
    mark();
    const box = h("input", { type: "checkbox", checked: Boolean(t.done), onchange: async () => {
      try {
        await api("PATCH", `/tasks/${t.id}`, { done: box.checked });
        t.done = box.checked;
      } catch (err) {
        box.checked = !box.checked;
        toast(err.message, true);
      }
      mark();
    } });
    const li = h("li", h("label", box, h("span", text, h("span.small.muted", { style: "display:block" }, t.owner || "Niemand zugeordnet", showMeeting && [" · ", h("a", { href: `#/meeting/${t.meeting_id}` }, t.meeting_title)]))),
      h("button.plain.small", { "aria-label": `Aufgabe löschen: ${t.text}`, onclick: doing(async () => { await api("DELETE", `/tasks/${t.id}`); li.remove(); }) }, "Löschen"));
    return li;
  }));
}

// ── The running meeting ───────────────────────────────────────────────────────────────────────────

export function live(data, state, onEnd) {
  const m = current;
  const off = new AbortController();
  const on = (type, fn) => m.addEventListener(type, (e) => fn(e.detail), { signal: off.signal });
  const time = h("span.num", clock(m.now()));
  const tick = setInterval(() => (time.textContent = clock(m.now())), 500);

  const seen = new Set();
  let names = data.names;
  const lines = h("ol.lines", { "aria-label": "Transkript" });
  const empty = h("p.muted", "Mitblick hört zu. Der erste Satz erscheint nach der ersten Sprechpause.");
  const left = h("section.col", empty, lines);
  const addLine = (l) => {
    if (seen.has(l.id)) return;
    seen.add(l.id);
    empty.hidden = true;
    const stick = left.scrollHeight - left.scrollTop - left.clientHeight < 80;
    const el = h(`li.line.${voiceClass(l.speaker)}`, { "data-id": l.id }, lineParts(l, names));
    el.at = l.at_ms;
    el.speaker = l.speaker;
    let before = null;
    for (let i = lines.lastChild; i && i.at > l.at_ms; i = i.previousSibling) before = i;
    lines.insertBefore(el, before);
    if (stick) left.scrollTop = left.scrollHeight;
  };
  data.lines.forEach(addLine);
  on("translation", (d) => {
    const at = lines.querySelector(`[data-id="${d.id}"] .translation`);
    if (at) { at.textContent = d.text; at.hidden = false; }
  });
  const translate = m.meeting.use_ai && state.ai && languages(data.meeting.translate_to, "Übersetzen: aus", { "aria-label": "Live-Übersetzung", onchange: doing(async () => {
    await api("POST", `/meetings/${m.meeting.id}/translate`, { language: translate.value });
    lines.querySelectorAll(".translation").forEach((t) => (t.hidden = true));
  }) });
  const people = h("div.row");
  const known = [];
  const paintPeople = () => people.replaceChildren(...voices(m.meeting.id, known, names, (now) => {
    names = now;
    for (const li of lines.children) li.querySelector(".who").textContent = speaker(li.speaker, names);
  }));

  const hints = h("ul.cards", { "aria-live": "polite" }, data.notes.filter((n) => n.kind === "hint").reverse().map(hintCard));
  const noHints = h("p.muted.small", { hidden: hints.children.length > 0 }, m.meeting.use_ai ? "Hinweise kommen von selbst, wenn es etwas Sinnvolles zu sagen gibt." : "KI-Hinweise sind für dieses Meeting aus.");
  const meet = (l) => {
    if (known.some((k) => k.speaker === l.speaker)) return;
    known.push(l);
    paintPeople();
    peopleHead.hidden = !people.children.length;
  };
  const peopleHead = h("h2", { hidden: true }, "Sprecher benennen");
  data.lines.forEach(meet);
  on("line", (d) => { addLine(d.line); meet(d.line); });
  on("comment", (d) => toast(`Lesezeichen: ${d.text}`));
  on("note", (d) => { noHints.hidden = true; hints.prepend(hintCard(d.note)); });
  on("info", (d) => toast(d.text));
  on("problem", (d) => toast(d.text, true));

  const offline = h("p.note.bad", { hidden: m.connected || m.now() < 3000 }, "Die Verbindung zu Mitblick ist unterbrochen. Der Ton wird bis zu zwei Minuten lang aufgehoben und dann nachgereicht.");
  on("connection", () => (offline.hidden = m.connected || m.ending));

  const picture = h("input", { type: "checkbox" });
  const { list, form } = chat(m.meeting.id, data.notes, state, async () => ({ at_ms: m.now(), image: picture.checked ? await m.picture() : null }));
  const preview = m.screen && h("video", { muted: true, autoplay: true, "aria-label": "Geteilter Bildschirm" });
  if (preview) preview.srcObject = new MediaStream(m.screen.getVideoTracks());

  const mute = h("button", { "aria-pressed": m.muted, onclick: () => {
    m.mute(!m.muted);
    mute.setAttribute("aria-pressed", m.muted);
    mute.textContent = m.muted ? "Mikrofon ist stumm" : "Mikrofon stummschalten";
  } }, m.muted ? "Mikrofon ist stumm" : "Mikrofon stummschalten");
  const stop = h("button.stop", { onclick: doing(async () => {
    stop.textContent = "Wird gespeichert …";
    await m.end();
    onEnd();
  }) }, "Beenden");
  on("shareended", () => { toast("Das Teilen ist beendet. Das Meeting wird abgeschlossen."); if (!stop.disabled) stop.click(); });

  const el = h("div.live",
    h("header.bar", h("span.dot"), h("h1.grow", { title: m.meeting.title }, m.meeting.title), time, translate, mute,
      h("button", { onclick: doing(async () => { await api("POST", `/meetings/${m.meeting.id}/marks`, { at_ms: m.now() }); toast("Lesezeichen gesetzt."); }) }, "Lesezeichen"),
      stop),
    h("div.cols", left, h("section.col", offline, preview,
      h("div.row", h("h2.grow", "Hinweise"), m.meeting.use_ai && state.ai && h("button.small", { onclick: () => m.send("hint") }, "Jetzt Hinweis")), noHints, hints,
      h("h2", "Fragen"), list, peopleHead, people)),
    h("footer.ask", form, preview && state.ai && check(picture, "Bild vom geteilten Bildschirm mitschicken", "Geht an die KI. Das Modell muss Bilder verstehen.")));
  el.close = () => { off.abort(); clearInterval(tick); if (preview) preview.srcObject = null; };
  requestAnimationFrame(() => (left.scrollTop = left.scrollHeight));
  return el;
}

// ── A past meeting ────────────────────────────────────────────────────────────────────────────────

export function detail(data, state, refresh, tabs, topics) {
  const m = data.meeting;
  const base = `/meetings/${m.id}`;
  const title = h("input.title-input", { value: m.title, maxLength: 200, "aria-label": "Titel", onchange: doing(async () => { await api("PATCH", base, { title: title.value || m.title }); refresh(); }) });
  const head = h("header", back(), title, h("p.muted", `${when(m.started_at)} · ${clock(m.duration_ms)}`), m.status !== "live" && h("div.row.sorts",
    select(m.kind, KINDS, { "aria-label": "Art des Gesprächs", onchange: doing(async (e) => { await api("PATCH", base, { kind: e.target.value }); }) }),
    select(m.topic_id ?? "", topicOptions(topics), { "aria-label": "Thema", onchange: doing(async (e) => { await api("PATCH", base, { topic_id: Number(e.target.value) || null }); toast("Thema gespeichert."); }) })));

  if (m.status === "live") {
    return h("div.page", head, h("p.note", "Dieses Meeting läuft noch, aber nicht in diesem Fenster. Wird es nirgends fortgesetzt, schließt Mitblick es nach zwei Minuten selbst ab."),
      h("div.row", h("button.stop", { onclick: doing(async () => {
        const last = data.lines.at(-1)?.at_ms ?? 0;
        await api("POST", `${base}/finish`, { duration_ms: last });
        refresh();
      }) }, "Jetzt abschließen")));
  }

  const busy = m.status !== "done";
  const player = m.media_kind && !busy && h(m.media_kind, { controls: true, preload: "metadata", src: `/api${base}/media` });
  const seek = (at_ms) => {
    if (!player) return;
    player.currentTime = Math.max(0, (at_ms - m.media_offset_ms) / 1000);
    player.play().catch(() => {});
  };
  const items = data.lines.map((l) => h("li", tabs.edit
    ? h("label.line.editing", h("time", clock(l.at_ms)), h("span.who", speaker(l.speaker, data.names)), h("textarea", { value: l.text, rows: Math.ceil(l.text.length / 45), maxLength: 5000, onchange: doing(async (e) => { if (e.target.value.trim()) await api("PATCH", `/lines/${l.id}`, { text: e.target.value }); }) }))
    : h(`${player ? "button" : "div"}.line.${voiceClass(l.speaker)}`, { onclick: player ? () => seek(l.at_ms) : null }, lineParts(l, data.names))));
  const script = h("div.scroll", h("ol.lines", items), !items.length && h("p.muted", busy ? "Das Transkript entsteht gerade." : "Es wurde nichts Gesprochenes erkannt."));
  if (player) {
    let lit = null;
    player.addEventListener("timeupdate", () => {
      const now = player.currentTime * 1000 + m.media_offset_ms + 200;
      const i = data.lines.findLastIndex((l) => l.at_ms <= now);
      const next = items[i]?.firstChild ?? null;
      if (next === lit) return;
      lit?.removeAttribute("aria-current");
      next?.setAttribute("aria-current", "true");
      lit = next;
      if (next && !player.paused) script.scrollTop = next.offsetTop - script.offsetTop - script.clientHeight / 3;
    });
    player.addEventListener("error", () => player.replaceWith(h("p.note", "Der Browser kann dieses Format nicht abspielen. Laden Sie die Aufnahme herunter und öffnen Sie sie in einem anderen Player.")));
  }

  const locked = busy || data.busy || !state.ai || !data.lines.length;
  const people = voices(m.id, data.lines, data.names, refresh);
  const tools = !busy && data.lines.length > 0 && h("div.row",
    h("button", { "aria-pressed": Boolean(tabs.edit), onclick: () => { tabs.edit = !tabs.edit; refresh(); } }, tabs.edit ? "Bearbeiten beenden" : "Transkript bearbeiten"),
    state.ai && languages(m.translate_to, "Nicht übersetzt", { disabled: locked, "aria-label": "Transkript übersetzen", onchange: doing(async (e) => { await api("POST", `${base}/translate`, { language: e.target.value }); refresh(); }) }));
  const { list, form } = chat(m.id, data.notes, state);
  const marks = data.notes.filter((n) => n.kind === "mark");
  const hints = data.notes.filter((n) => n.kind === "hint");
  const newTask = h("input", { placeholder: "Neue Aufgabe", maxLength: 500, "aria-label": "Neue Aufgabe" });
  const write = h("button", { disabled: busy || !state.ai || !data.lines.length, onclick: doing(async () => { await api("POST", `${base}/protocol`); refresh(); }) }, m.summary ? "Neu schreiben" : "Protokoll schreiben");
  const panels = {
    Protokoll: () => h("div.field", m.summary ? markdown(m.summary) : h("p.muted", busy ? "Das Protokoll entsteht gerade." : state.ai ? "Es gibt noch kein Protokoll." : "Für ein Protokoll muss ein Administrator unter „Einstellungen“ eine KI einrichten."), h("div.row", write)),
    Notizen: () => h("div.field", m.details ? markdown(m.details) : h("p.muted", data.busy ? "Die Notizen entstehen gerade." : "Ausführliche Notizen gehen das Gespräch der Reihe nach durch."), h("div.row", h("button", { disabled: locked, onclick: doing(async () => { await api("POST", `${base}/details`); refresh(); }) }, m.details ? "Neu schreiben" : "Notizen schreiben"))),
    Aufgaben: () => h("div.field", taskList(data.tasks), h("form.row", { onsubmit: doing(async () => { if (newTask.value.trim()) { await api("POST", `${base}/tasks`, { text: newTask.value }); refresh(); } }) }, h("div.grow", newTask), h("button", "Hinzufügen"))),
    Fragen: () => h("div.field", list, form),
    Lesezeichen: () => marks.length ? h("ul.tasks", marks.map((n) => {
      const li = h("li", h("button.plain.num", { onclick: () => seek(n.at_ms) }, clock(n.at_ms)), h("span.grow", { style: "flex:1" }, n.text, n.comment && h("span.small.muted", { style: "display:block" }, n.comment)), h("button.plain.small", { onclick: doing(async () => { await api("DELETE", `/notes/${n.id}`); li.remove(); }) }, "Löschen"));
      return li;
    })) : h("p.muted", "In diesem Meeting wurden keine Lesezeichen gesetzt."),
    Sprecher: people.length && (() => h("div.field", h("p.muted", "Geben Sie den Stimmen Namen. Zwei Stimmen mit demselben Namen werden zusammengelegt."), h("div.row", people), shares(data))),
    Vorbereitung: (m.prep || data.files.length) && (() => h("div.field", m.prep && h("p", { style: "white-space:pre-wrap" }, m.prep), data.files.length > 0 && h("p.muted", `Unterlagen: ${data.files.map((f) => f.name).join(", ")}`))),
    Hinweise: hints.length && (() => h("ul.cards", hints.map(hintCard))),
  };
  const panel = h("div", { role: "tabpanel" });
  const bar = h("div.tabs", { role: "tablist" }, Object.keys(panels).filter((k) => panels[k]).map((k) => h("button", { role: "tab", onclick: () => show(k) }, k)));
  const show = (k) => {
    tabs.open = k;
    for (const b of bar.children) b.setAttribute("aria-selected", b.textContent === k);
    panel.replaceChildren(panels[k]());
  };
  show(panels[tabs.open] ? tabs.open : "Protokoll");

  const erase = h("button.plain", { onclick: doing(async () => {
    if (!confirm(`„${m.title}“ mit Transkript und Aufnahme endgültig löschen?`)) return;
    await api("DELETE", base);
    go("/");
    refresh();
  }) }, "Löschen");
  const link = (href, text) => h("button", { onclick: () => h("a", { href, download: "" }).click() }, text);
  const note = m.status === "transcribing" ? h("div.note", h("p", "Die Aufnahme wird mitgeschrieben …"), h("progress", { max: 1, value: m.progress })) : busy ? h("p.note", "Das Meeting wird fertiggestellt …") : data.busy ? h("p.note", "Die KI arbeitet noch an diesem Meeting …") : m.error ? h("p.note.bad", m.error) : null;
  return h("div.page.wide", head,
    h("div.row", link(`/api${base}/export`, "Als Markdown speichern"), player && link(`/api${base}/media?download=true`, m.media_kind === "video" ? "Video herunterladen" : "Ton herunterladen"), erase),
    note, tools,
    m.media_kind === "video" && player ? h("div.watch", player, script) : h("div.watch.solo", player, script),
    h("section.box", bar, panel));
}

/** How much each voice said, by words. */
function shares(data) {
  const words = new Map();
  for (const l of data.lines) {
    const who = speaker(l.speaker, data.names);
    words.set(who, (words.get(who) ?? 0) + l.text.split(/\s+/).length);
  }
  const all = [...words.values()].reduce((a, b) => a + b, 0);
  return h("div.shares", [...words].sort((a, b) => b[1] - a[1]).map(([who, n]) => share(who, n, all, `${Math.round((n / all) * 100)} %`)));
}
const share = (label, n, all, text) => h("div.share", h("span", label), h("span.track", h("span", { style: `width:${all ? (n / all) * 100 : 0}%` })), h("span.num", text));

// ── Questions across meetings, topics, statistics ─────────────────────────────────────────────────

export function askAll(state, asks, topics) {
  const topic = select("", [["", "Alle Meetings"], ...topics.map((t) => [t.id, t.name])], { "aria-label": "Wo suchen" });
  const input = h("input", { placeholder: "Zum Beispiel: Was haben wir zum Budget entschieden?", maxLength: 4000, disabled: !state.ai, "aria-label": "Frage" });
  const list = h("div.answers");
  const card = (a) => h("article.box", h("h2", a.question), markdown(a.answer), a.sources.length > 0 && h("p.small", "Aus: ", a.sources.flatMap((s, i) => [i ? ", " : "", h("a", { href: `#/meeting/${s.id}` }, s.title)])));
  asks.forEach((a) => list.append(card(a)));
  const form = h("form.box", { onsubmit: doing(async () => {
    const question = input.value.trim();
    if (!question) return;
    const wait = h("p.muted", { role: "status" }, "Die KI liest in Ihren Meetings nach …");
    list.prepend(wait);
    try {
      const a = await api("POST", "/asks", { question, topic_id: Number(topic.value) || null });
      wait.replaceWith(card(a));
      input.value = "";
    } finally {
      wait.remove();
    }
  }) }, h("div.row", h("div.grow", input), topic, h("button.main", { disabled: !state.ai }, "Fragen")),
    h("p.small.muted", state.ai ? "Passende Ausschnitte aus Transkripten, Protokollen und Unterlagen gehen an die KI. Meetings, die ohne KI liefen, bleiben außen vor." : "Dafür muss ein Administrator unter „Einstellungen“ eine KI einrichten."));
  return h("div.page", h("header", back(), h("h1", "Alle Meetings fragen")), form, list,
    asks.length > 0 && h("div.row", h("button.plain", { onclick: doing(async () => { if (confirm("Alle Fragen und Antworten löschen?")) { await api("DELETE", "/asks"); list.replaceChildren(); } }) }, "Verlauf löschen")));
}

function fileRows(files, showTopic) {
  return h("ul.tasks", files.map((f) => {
    const li = h("li", h("span", { style: "flex:1;overflow-wrap:anywhere" }, f.name, h("span.small.muted", { style: "display:block" }, `${f.length.toLocaleString("de-DE")} Zeichen`, showTopic && f.topic && ` · ${f.topic}`)),
      h("button.plain.small", { "aria-label": `${f.name} löschen`, onclick: doing(async () => { if (confirm(`„${f.name}“ aus Mitblick löschen?`)) { await api("DELETE", `/files/${f.id}`); li.remove(); } }) }, "Löschen"));
    return li;
  }));
}

export function topicList(topics, files, refresh) {
  const name = h("input", { maxLength: 120, placeholder: "Name des Themas, zum Beispiel ein Projekt oder Kunde", "aria-label": "Name des Themas" });
  return h("div.page", h("header", back(), h("h1", "Themen und Unterlagen")),
    h("section.box", h("p.muted", "Ein Thema fasst Meetings zusammen. Seine Beschreibung und seine Unterlagen kennt die KI in jedem Meeting dazu."),
      h("form.row", { onsubmit: doing(async () => { if (name.value.trim()) go(`/thema/${(await api("POST", "/topics", { name: name.value })).id}`); }) }, h("div.grow", name), h("button.main", "Anlegen")),
      topics.length > 0 && h("ul.tasks", topics.map((t) => h("li", h("a", { href: `#/thema/${t.id}`, style: "flex:1" }, t.name), h("span.muted", t.meetings === 1 ? "1 Meeting" : `${t.meetings} Meetings`))))),
    h("section.box", h("div", h("h2", "Alle Unterlagen"), h("p.muted", "PDF, Word, PowerPoint und Text. Mitblick speichert den Text daraus.")), files.length > 0 && fileRows(files, true), h("div.row", addFiles(null, refresh))));
}

export function topicPage(data, state, refresh) {
  const t = data.topic;
  const name = h("input.title-input", { value: t.name, maxLength: 120, "aria-label": "Name des Themas" });
  const about = h("textarea", { value: t.about, rows: 4, maxLength: 10000, placeholder: "Worum geht es, wer ist beteiligt, worauf soll die KI achten?" });
  const save = doing(async () => { await api("PUT", `/topics/${t.id}`, { name: name.value.trim() || t.name, about: about.value }); toast("Gespeichert."); });
  name.onchange = save;
  about.onchange = save;
  return h("div.page", h("header", h("a", { href: "#/themen" }, "‹ Themen"), name),
    h("section.box", field("Beschreibung", about)),
    h("section.box", h("h2", "Überblick"), t.insight ? [markdown(t.insight), h("p.small.muted", `Stand: ${when(t.insight_at)}`)] : h("p.muted", "Die KI fasst alle Protokolle dieses Themas zusammen: Stand, Entscheidungen, offene Punkte."),
      h("div.row", h("button", { disabled: !state.ai || !data.meetings.length, onclick: doing(async () => { await api("POST", `/topics/${t.id}/insight`); refresh(); }) }, t.insight ? "Aktualisieren" : "Überblick schreiben"))),
    h("section.box", h("h2", "Meetings"), data.meetings.length ? h("ul.tasks", data.meetings.map((m) => h("li", h("a", { href: `#/meeting/${m.id}`, style: "flex:1" }, m.title), h("span.muted.num", when(m.started_at))))) : h("p.muted", "Ordnen Sie Meetings beim Start oder auf ihrer Seite diesem Thema zu.")),
    h("section.box", h("h2", "Offene Aufgaben"), taskList(data.tasks, true)),
    h("section.box", h("h2", "Unterlagen"), data.files.length > 0 && fileRows(data.files), h("div.row", addFiles(t.id, refresh))),
    h("div.row", h("button.plain", { onclick: doing(async () => { if (confirm(`Das Thema „${t.name}“ löschen? Meetings und Unterlagen bleiben erhalten.`)) { await api("DELETE", `/topics/${t.id}`); go("/themen"); } }) }, "Thema löschen")));
}

const hours = (ms) => (ms < 3_600_000 ? `${Math.round(ms / 60_000)} Min.` : `${(ms / 3_600_000).toLocaleString("de-DE", { maximumFractionDigits: 1 })} Std.`);

export function stats(s) {
  const most = Math.max(...s.weeks.map((w) => w.duration_ms), 1);
  const words = s.words_me + s.words_others;
  const day = (ms) => new Date(ms).toLocaleDateString("de-DE", { day: "numeric", month: "numeric" });
  return h("div.page", h("header", back(), h("h1", "Statistik")),
    h("section.box", h("p", `${s.meetings === 1 ? "1 Meeting" : `${s.meetings} Meetings`} · insgesamt ${hours(s.duration_ms)} · ${s.tasks_done} von ${s.tasks} Aufgaben erledigt`)),
    h("section.box", h("h2", "Zeit pro Woche"), h("div.shares", s.weeks.map((w) => share(`ab ${day(w.start)}`, w.duration_ms, most, w.meetings ? `${hours(w.duration_ms)}, ${w.meetings === 1 ? "1 Meeting" : `${w.meetings} Meetings`}` : "")))),
    h("section.box", h("div", h("h2", "Redeanteil in Online-Meetings"), h("p.muted", "Nach Wörtern gezählt.")), words ? h("div.shares", share("Ich", s.words_me, words, `${Math.round((s.words_me / words) * 100)} %`), share("Andere", s.words_others, words, `${Math.round((s.words_others / words) * 100)} %`)) : h("p.muted", "Noch keine Online-Meetings.")));
}

// ── Tasks and settings ────────────────────────────────────────────────────────────────────────────

export const tasks = (all) => h("div.page", h("header", back(), h("h1", "Aufgaben")), h("section.box", taskList(all, true)));

export function settings(s, refresh) {
  const hook = h("input", { value: s.webhook_url, maxLength: 1000, inputMode: "url", placeholder: "https://" });
  const vocabulary = h("textarea", { value: s.vocabulary, rows: 5, maxLength: 20000, placeholder: "Kundenportal\nEs vier Hana = S/4HANA" });
  const pace = select(s.pace, [["selten", "Selten"], ["normal", "Normal"], ["oft", "Oft"]]);
  const own = h("form.box", { onsubmit: doing(async () => { await api("PUT", "/settings", { vocabulary: vocabulary.value, pace: pace.value, webhook_url: hook.value }); toast("Gespeichert."); refresh(); }) },
    h("div", h("h2", "Für Sie"), h("p.muted", "Gilt nur für Ihr Konto.")),
    field("Live-Hinweise", pace, "Wie oft die KI im Gespräch von selbst nach einem Hinweis sucht. Öfter kostet mehr."),
    field("Eigene Begriffe", vocabulary, "Ein Begriff pro Zeile, etwa Namen und Produkte. Fast richtig Gehörtes wird verbessert. Wird etwas ganz anders gehört, hilft „falsch = richtig“."),
    field("Webhook", hook, "Schickt Protokoll, Aufgaben und Lesezeichen nach jedem Meeting an diese Adresse, zum Beispiel an n8n, Make oder Zapier."),
    h("div.row", h("button.main", "Speichern")));
  return h("div.page", h("header", back(), h("h1", "Einstellungen")), own, s.ai && aiSettings(s.ai, refresh),
    h("section.box", h("h2", "Speicher"), h("p", `Ihre Aufnahmen belegen ${size(s.media_bytes)}. Frei sind noch ${size(s.free_bytes)}.`)));
}

function aiSettings(s, refresh) {
  const model = h("input", { value: s.model, maxLength: 200, autocomplete: "off" });
  model.setAttribute("list", "models");
  const options = h("datalist", { id: "models" });
  const url = h("input", { value: s.base_url, maxLength: 500, inputMode: "url" });
  const key = h("input", { type: "password", autocomplete: "off", maxLength: 1000, placeholder: s.has_key ? "Gespeichert. Leer lassen, um ihn zu behalten." : "" });
  const details = h("div.field", { style: "gap:1.1rem" });
  const paint = (provider) => {
    details.hidden = provider === "none";
    url.placeholder = provider === "anthropic" ? "https://api.anthropic.com/v1" : "https://api.openai.com/v1";
  };
  const provider = choices("provider", "KI für Hinweise, Fragen und Protokoll", s.provider, [["none", "Keine", "Nur Aufnahme und Transkript"], ["openai", "OpenAI oder kompatibel", "Auch Ollama und LM Studio auf dem eigenen Rechner"], ["anthropic", "Anthropic", "Claude-Modelle"]], paint);
  const save = () => api("PUT", "/ai", { provider: form.elements.provider.value, base_url: url.value, model: model.value, ...(key.value ? { api_key: key.value } : {}) });
  details.append(
    field("API-Schlüssel", key, "Liegt nur im Datenbereich von Mitblick."),
    field("Adresse", url, "Leer lassen für den Anbieter selbst. Für Ollama auf demselben Rechner: http://host.docker.internal:11434/v1"),
    field("Modell", model), options,
    h("div.row",
      h("button", { type: "button", onclick: doing(async () => {
        await save();
        const found = await api("GET", "/ai/models");
        options.replaceChildren(...found.map((id) => h("option", { value: id })));
        toast(`Gefundene Modelle: ${found.length}. Klicken Sie in das Feld „Modell“.`);
        model.focus();
      }) }, "Modelle laden"),
      h("button", { type: "button", onclick: doing(async () => { await save(); await api("POST", "/ai/test"); toast("Die KI antwortet."); refresh(); }) }, "Verbindung testen")));
  const form = h("form.box", { onsubmit: doing(async () => { await save(); toast("Gespeichert."); refresh(); }) },
    h("div", h("h2", "KI für alle Konten"), h("p.muted", "Nur Administratoren sehen und ändern das. Die Kosten laufen über diesen einen Zugang.")),
    provider, details, h("div.row", h("button.main", "KI speichern")));
  paint(s.provider);
  return form;
}

// ── Accounts ──────────────────────────────────────────────────────────────────────────────────────

const secret = (fresh) => h("input", { type: "password", autocomplete: fresh ? "new-password" : "current-password", required: true, minLength: fresh ? 10 : 0, maxLength: 500 });
const userName = () => h("input", { autocomplete: "username", required: true, maxLength: 60, autocapitalize: "none", spellcheck: false });
const enter = async (path, body) => { await api("POST", path, body); dispatchEvent(new Event("signedin")); };
const LENGTH = "Mindestens 10 Zeichen.";

export function login() {
  const name = userName();
  const password = secret(false);
  return h("div.page.door", h("h1", "Mitblick"), h("form.box", { onsubmit: doing(() => enter("/login", { name: name.value, password: password.value })) },
    field("Benutzername", name), field("Passwort", password), h("div.row", h("button.main", "Anmelden")),
    h("p.small.muted", "Passwort vergessen? Ein Administrator kann Ihnen ein neues geben.")));
}

export function setup(state) {
  if (state.blocked) return h("div.page.door", h("h1", "Mitblick einrichten"), h("p.note.bad", "Mitblick ist für andere Geräte freigegeben, aber noch nicht geschützt. Setzen Sie MITBLICK_PASSWORD und starten Sie Mitblick neu. Das Passwort wird hier einmal abgefragt."));
  const code = secret(false);
  code.autocomplete = "off";
  const name = userName();
  const password = secret(true);
  return h("div.page.door", h("h1", "Mitblick einrichten"), h("form.box", { onsubmit: doing(() => enter("/setup", { name: name.value, password: password.value, code: state.code ? code.value : "" })) },
    h("p", "Legen Sie das erste Konto an. Es ist Administrator und kann weitere Konten anlegen. Schon vorhandene Meetings gehören danach zu diesem Konto."),
    state.code && field("Einrichtungspasswort", code, "Der Wert von MITBLICK_PASSWORD. Er wird nur dieses eine Mal gebraucht."),
    field("Benutzername", name), field("Passwort", password, LENGTH), h("div.row", h("button.main", "Konto anlegen"))));
}

function passwordForm(done) {
  const old = secret(false);
  const fresh = secret(true);
  return h("form.box", { onsubmit: doing(async () => { await api("POST", "/password", { old: old.value, new: fresh.value }); done(); }) },
    h("h2", "Passwort ändern"), field("Bisheriges Passwort", old), field("Neues Passwort", fresh, `${LENGTH} Andere Geräte werden dabei abgemeldet.`), h("div.row", h("button.main", "Passwort ändern")));
}

export const firstPassword = () => h("div.page.door", h("h1", "Willkommen bei Mitblick"), h("p", "Sie haben ein vorläufiges Passwort bekommen. Legen Sie jetzt ein eigenes fest, das nur Sie kennen."), passwordForm(() => dispatchEvent(new Event("signedin"))));

export function account(user, users, refresh) {
  return h("div.page", h("header", back(), h("h1", "Konto"), h("p.muted", `Angemeldet als ${user.name}${user.admin ? " (Administrator)" : ""}`)),
    passwordForm(() => { toast("Passwort geändert."); refresh(); }), users && userList(users, refresh));
}

function userList(users, refresh) {
  const name = h("input", { required: true, maxLength: 60, autocomplete: "off", autocapitalize: "none", spellcheck: false });
  const password = secret(true);
  const admin = h("input", { type: "checkbox" });
  const row = (u) => {
    const path = `/users/${u.id}`;
    const given = secret(true);
    const reset = h("form.row", { hidden: true, onsubmit: doing(async () => { await api("PATCH", path, { password: given.value }); toast(`${u.name} hat ein neues vorläufiges Passwort und wurde überall abgemeldet.`); refresh(); }) }, h("div.grow", given), h("button", "Setzen"));
    given.setAttribute("aria-label", `Neues vorläufiges Passwort für ${u.name}`);
    given.placeholder = "Vorläufiges Passwort, mindestens 10 Zeichen";
    return h("li.user", h("div.row", h("span.grow", u.name, h("span.small.muted", { style: "display:block" }, u.admin ? "Administrator" : "Benutzer", u.must_change ? " · hat noch kein eigenes Passwort festgelegt" : "")),
      u.me ? h("span.small.muted", "Das sind Sie") : [
        h("button.small", { onclick: () => { reset.hidden = !reset.hidden; if (!reset.hidden) given.focus(); } }, "Neues Passwort"),
        h("button.small", { onclick: doing(async () => { await api("PATCH", path, { admin: !u.admin }); refresh(); }) }, u.admin ? "Administrator entziehen" : "Zum Administrator machen"),
        h("button.plain.small", { "aria-label": `${u.name} löschen`, onclick: doing(async () => { if (confirm(`Das Konto „${u.name}“ mit allen Meetings, Aufnahmen und Unterlagen endgültig löschen?`)) { await api("DELETE", path); refresh(); } }) }, "Löschen")]), reset);
  };
  return h("section.box", h("div", h("h2", "Alle Konten"), h("p.muted", "Jedes Konto sieht nur die eigenen Meetings, Transkripte, Themen, Unterlagen und Aufgaben. Auch Administratoren sehen hier nichts von anderen.")),
    h("ul.tasks", users.map(row)),
    h("form.field", { style: "gap:1.1rem", onsubmit: doing(async () => { await api("POST", "/users", { name: name.value, password: password.value, admin: admin.checked }); toast(`Das Konto „${name.value.trim()}“ ist angelegt.`); name.value = password.value = ""; refresh(); }) },
      h("h2", "Neues Konto"), h("div.pair", field("Benutzername", name), field("Vorläufiges Passwort", password, `${LENGTH} Bei der ersten Anmeldung wird ein eigenes festgelegt.`)),
      check(admin, "Administrator", "Darf Konten verwalten und die KI einrichten."), h("div.row", h("button.main", "Konto anlegen"))));
}
