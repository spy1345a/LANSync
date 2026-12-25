import { connect, send, state } from "./sync.js";
import { load, unload, update } from "./player.js";

export const $ = (id) => document.getElementById(id);
export const time = (s) =>
  new Date(Math.max(0, s || 0) * 1000)
    .toISOString()
    .slice(s >= 3600 ? 11 : 14, 19);
export async function json(url) {
  const r = await fetch(url);
  if (!r.ok) throw Error((await r.json()).detail);
  return r.json();
}
export let items = [];
let active,
  libraryRevision,
  scanning,
  generation = 0;
function show(player) {
  $("player").hidden = $("back").hidden = !player;
  $("library").hidden = player;
  $("current").hidden = player || !active;
}
function draw() {
  const field = $("sort").value;
  const matches = items.filter((m) =>
    (m.name + " " + m.title)
      .toLowerCase()
      .includes($("search").value.toLowerCase()),
  );
  if (field !== "name")
    matches.sort((a, b) => (b[field] || 0) - (a[field] || 0));
  $("grid").replaceChildren(...matches.map((m) => m.card));
  if (!matches.length) $("grid").textContent = "No matching videos";
}
async function scan(refresh = false) {
  const token = ++generation;
  const listing = await json("/api/library?rescan=" + refresh);
  if (token !== generation) return;
  const existing = new Map(items.map((m) => [m.id, m]));
  items = listing.map((m) => existing.get(m.id) || m);
  for (const m of items) {
    if (m.card && !m.card.disabled) continue;
    const card = (m.card = document.createElement("button"));
    const img = document.createElement("img");
    img.alt = "Preview unavailable";
    img.loading = "lazy";
    img.src = "/api/thumb/" + m.id;
    const name = document.createElement("b"),
      file = document.createElement("small"),
      meta = document.createElement("small");
    name.textContent = m.title;
    file.textContent = m.name;
    meta.textContent = "Reading tracks…";
    card.classList.toggle("active", active === m.id);
    card.append(img, name, file, meta);
    card.onclick = async () => {
      if (active === m.id) return show(true);
      try {
        if (!m.duration) Object.assign(m, await json("/api/info/" + m.id));
        if (!m.duration) throw Error("This file has no seekable duration");
        send("select", m.id);
      } catch (e) {
        report(e);
      }
    };
  }
  draw();
  let i = 0;
  async function worker() {
    while (i < items.length && token === generation) {
      const m = items[i++];
      if (m.duration) continue;
      try {
        Object.assign(m, await json("/api/info/" + m.id));
        m.card.lastChild.textContent = `${time(m.duration)} · ${m.width}×${m.height} · ${m.format.toUpperCase()} · ${(m.size / 1048576).toFixed(1)} MB · ${m.audio.length} audio · ${m.subtitles.length} subs`;
      } catch {
        m.card.lastChild.textContent = "Cannot read video";
        m.card.disabled = true;
      }
    }
  }
  Promise.all([worker(), worker(), worker()]).then(() => {
    if (token === generation) draw();
  });
}
$("back").onclick = () => show(false);
$("current").onclick = () => show(true);
$("refresh").onclick = () => scan(true).catch(report);
$("search").oninput = $("sort").onchange = draw;
export function report(e) {
  $("error").textContent = e.message || String(e);
}
function leave() {
  if (!active) return;
  active = undefined;
  unload();
  for (const m of items) m.card.classList.remove("active");
  show(false);
}
window.addEventListener("pagehide", leave);
async function receive(reconnected) {
  if (!state.media) leave();
  if (reconnected || libraryRevision !== state.libraryRevision) {
    libraryRevision = state.libraryRevision;
    scanning = scan().catch((e) => {
      libraryRevision = undefined;
      report(e);
    });
  }
  await scanning;
  if (state.media && active !== state.media) {
    if (!items.some((m) => m.id === state.media)) return;
    active = state.media;
    for (const m of items) m.card.classList.toggle("active", m.id === active);
    show(true);
    await load(active);
  }
  update();
}
connect((first) => receive(first).catch(report));
