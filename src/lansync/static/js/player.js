import { state, target, send, rtt, who } from "./sync.js";
import { $, items, time, json, report } from "./library.js";
import { configure, bitmap, display } from "./tracks.js";
import { choose } from "./stream.js";

const v = document.querySelector("video");
let media,
  mode,
  loading = true,
  blocked = false,
  waiting = 0,
  attempting = false;
const thresholds = { soft: 0.1, hard: 0.5 };
const toggle = () => send(state.playing ? "pause" : "play");
function seek(t) {
  send("seek", Math.max(0, t));
}
async function step(n) {
  const i = items.findIndex((m) => m.id === state.media);
  const next = items[(i + n + items.length) % items.length];
  if (!next) return;
  try {
    await json("/api/info/" + next.id);
    send("select", next.id);
  } catch (e) {
    report(e);
  }
}
async function play() {
  if (attempting) return;
  attempting = true;
  try {
    await v.play();
    blocked = false;
    $("join").hidden = true;
  } catch (e) {
    if (e.name === "NotAllowedError") {
      blocked = true;
      $("join").hidden = false;
    } else if (e.name !== "AbortError") report(e);
  } finally {
    attempting = false;
  }
}
function volume(x) {
  v.volume = Math.min(1, Math.max(0, x));
  v.muted = false;
}
function fullscreen() {
  if (document.fullscreenElement) document.exitFullscreen();
  else if ($("screen").requestFullscreen)
    $("screen").requestFullscreen().catch(report);
  else v.webkitEnterFullscreen?.();
}
function bind() {
  $("join").onclick = play;
  $("play").onclick = v.onclick = toggle;
  $("seek").onchange = (e) => seek(+e.target.value);
  $("speed").onchange = (e) => send("speed", +e.target.value);
  $("prev").onclick = () => step(-1);
  $("next").onclick = () => step(1);
  $("mute").onclick = () => (v.muted = !v.muted);
  $("volume").oninput = (e) => volume(+e.target.value);
  v.onvolumechange = () => {
    $("volume").value = v.volume;
    $("mute").textContent = v.muted ? "Unmute" : "Mute";
  };
  $("full").onclick = fullscreen;
  document.addEventListener("keydown", (e) => {
    if (
      $("player").hidden ||
      e.target.matches("input,select,textarea,[contenteditable]") ||
      e.altKey ||
      e.ctrlKey ||
      e.metaKey
    )
      return;
    if (e.key === " " && e.target.matches("button,summary")) return;
    const fn = {
      " ": toggle,
      arrowleft: () => seek(target() - 5),
      arrowright: () => seek(target() + 5),
      arrowup: () => volume(v.volume + 0.05),
      arrowdown: () => volume(v.volume - 0.05),
      f: fullscreen,
      m: () => $("mute").click(),
      c: () => {
        const s = $("subs");
        if (s.options.length > 1) {
          s.selectedIndex = s.selectedIndex ? 0 : 1;
          s.onchange();
        }
      },
    }[e.key.toLowerCase()];
    if (fn) {
      e.preventDefault();
      fn();
    }
  });
}
document.addEventListener("DOMContentLoaded", bind);
export async function load(id) {
  loading = true;
  waiting = 0;
  blocked = false;
  $("join").hidden = true;
  const item = items.find((m) => m.id === id);
  const info = await json("/api/info/" + id);
  if (state.media !== id) return;
  media = Object.assign(item, info);
  $("title").textContent = item.title;
  $("seek").max = item.duration;
  $("total").textContent = time(item.duration);
  configure(media, () => start().catch(report));
  await start();
}
let hls,
  sequence = 0,
  stats = {};
async function start(force) {
  const token = ++sequence,
    audio = +$("audio").value,
    burn = bitmap(),
    m = media;
  loading = true;
  $("status").textContent = "Loading…";
  $("error").textContent = "";
  const choice = force || (await choose(m, audio, burn));
  if (token !== sequence || m.id !== state.media) return;
  stats = {};
  mode = choice;
  hls?.destroy();
  hls = null;
  v.onerror = null;
  v.pause();
  v.removeAttribute("src");
  v.load();
  function failed(reason) {
    if (token !== sequence) return;
    if (choice === "direct" && ["h264", "hevc"].includes(m.codec))
      start("copy").catch(report);
    else if (choice !== "encode") start("encode").catch(report);
    else {
      report(`Playback failed: ${reason}`);
      loading = true;
      send("ready");
      $("status").textContent = "Unavailable";
    }
  }
  v.onloadedmetadata = () => {
    if (token !== sequence) return;
    v.currentTime = Math.min(target(), m.duration);
    display(m);
    update();
  };
  if (choice === "direct") {
    v.onerror = () => failed("Browser rejected file");
    v.src = "/media/" + m.id;
  } else {
    const url = `/hls/${m.id}/master.m3u8?mode=${choice}&audio=${audio}&burn=${burn}`;
    if (Hls.isSupported()) {
      hls = new Hls({
        startPosition: target(),
        maxBufferLength: 12,
        maxMaxBufferLength: 24,
        backBufferLength: 12,
        fragLoadingTimeOut: 50000,
      });
      hls.on(Hls.Events.ERROR, (_, e) => {
        if (e.fatal)
          failed(e.response?.code === 503 ? "Transcode queue full" : e.details);
      });
      hls.loadSource(url);
      hls.attachMedia(v);
    } else if (v.canPlayType("application/vnd.apple.mpegurl")) {
      v.onerror = () => failed("HLS unavailable");
      v.src = url;
    } else
      return failed(
        "This browser requires Media Source Extensions or native HLS",
      );
  }
  loading = false;
  update();
}
setInterval(async () => {
  if (!media || mode !== "encode" || !$("details").open) return;
  try {
    stats = await json(`/hls/${media.id}/stats?burn=${bitmap()}`);
  } catch {}
}, 1500);
export function update() {
  if (!media || loading || media.id !== state.media) return;
  const t = Math.min(media.duration, target()),
    drift = t - v.currentTime;
  $("elapsed").textContent = time(v.currentTime);
  if (!$("seek").matches(":active")) $("seek").value = v.currentTime;
  $("play").textContent = state.playing ? "Pause" : "Play";
  $("speed").value = state.speed;
  const stall = state.buffering.length > 0;
  const running = state.playing && !stall;
  if (!running && !v.paused) v.pause();
  if (
    v.readyState >= 1 &&
    !v.seeking &&
    Math.abs(drift) > (running ? thresholds.hard : 0.05)
  ) {
    v.currentTime = t;
  }
  const rate =
    state.speed +
    (running && Math.abs(drift) > thresholds.soft
      ? Math.sign(drift) * 0.05
      : 0);
  if (v.playbackRate !== rate) v.playbackRate = rate;
  if (running && v.paused && !blocked && (!v.ended || t < media.duration - 0.2))
    play();
  if (state.playing && !blocked && v.readyState < 3 && !v.ended && !v.error) {
    waiting ||= performance.now();
    if (performance.now() - waiting > 1200 && !state.buffering.includes(who)) {
      send("buffer");
      waiting = performance.now();
    }
  } else {
    if (waiting || state.buffering.includes(who)) send("ready");
    waiting = 0;
  }
  $("status").textContent = stall
    ? "Buffering · viewer " + state.buffering.join(", ")
    : waiting
      ? "Loading…"
      : blocked
        ? "Join to synchronize"
        : Math.abs(drift) < 0.25
          ? "Synchronized"
          : "Correcting drift";
  const a = media.audio[$("audio").value];
  const convert =
    mode !== "direct" && a && (a.codec !== "aac" || a.channels > 2);
  $("info").textContent =
    `Source: ${media.format} / ${media.codec} · ${media.width}×${media.height} · ${media.fps.toFixed(2)} fps
Source bitrate: ${media.bitrate ? Math.round(media.bitrate / 1000) + " kb/s" : "unknown"}
Mode: ${mode === "direct" ? "Direct · browser decoder" : mode === "copy" ? "Video remux · " + media.codec : "Transcode · " + (stats.pipeline || "awaiting segment")}
Audio: ${a?.codec || "none"}${convert ? " → AAC stereo" : ""}
${stats.kbps ? `Video segment: ${stats.kbps} kb/s · ${stats.speed || ""}\n` : ""}${media.capabilities ? `Browser estimate: smooth ${media.capabilities.smooth}, efficient ${media.capabilities.powerEfficient}\n` : ""}Output: ${mode === "encode" ? "H.264" : media.codec}
Drift: ${Math.round(drift * 1000)} ms · RTT: ${rtt === undefined ? "—" : Math.round(rtt * 1000) + " ms"} · ${$("status").textContent}`;
}
setInterval(update, 200);
