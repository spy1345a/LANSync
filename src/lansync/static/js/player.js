import { state, target, send, rtt, who } from "./sync.js";
import { $, items, time, json, report } from "./library.js";
import { configure, bitmap, display, clear } from "./tracks.js";
import { choose } from "./stream.js";

const v = document.querySelector("video");
let media,
  mode,
  loading = true,
  blocked = false,
  waiting = 0,
  reported = false,
  started = false,
  lastSeek,
  attempting = false;
const thresholds = { soft: 0.1, hard: 0.5 };
const bufferAhead = 24; // Seconds of media, independent of the shared clock.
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
async function orient(full) {
  const orientation = window.screen.orientation;
  if (!orientation?.lock) return;
  try {
    if (full) await orientation.lock("landscape");
    else orientation.unlock();
  } catch {
    // Orientation locks are optional and may require native fullscreen.
  }
}
function expanded(full) {
  const screen = $("screen");
  if (screen.classList.contains("expanded") !== full) orient(full);
  screen.classList.toggle("expanded", full);
  icon("full", full, full ? "Exit fullscreen" : "Fullscreen", "F");
  settings(false);
  if (full) screen.focus({ preventScroll: true });
}
function nativeScreen() {
  return document.fullscreenElement || document.webkitFullscreenElement;
}
async function fullscreen() {
  const screen = $("screen");
  if (nativeScreen() === screen) {
    try {
      await (document.exitFullscreen || document.webkitExitFullscreen).call(
        document,
      );
    } catch (error) {
      report(error);
    }
    return;
  }
  if (screen.classList.contains("expanded")) return expanded(false);
  try {
    if (screen.requestFullscreen) {
      await screen.requestFullscreen({ navigationUI: "hide" });
      return;
    }
    if (screen.webkitRequestFullscreen) {
      screen.webkitRequestFullscreen();
      return;
    }
  } catch {
    // Some mobile browsers only allow native fullscreen for the video itself.
  }
  expanded(true);
}
let fitTimer;
function applyFit() {
  const fit = $("fit");
  v.style.objectFit = fit.value;
  try {
    localStorage.setItem("lansync.fit", fit.value);
  } catch {}
  const feedback = $("fit-feedback");
  feedback.textContent = fit.selectedOptions[0].text;
  feedback.hidden = false;
  clearTimeout(fitTimer);
  fitTimer = setTimeout(() => (feedback.hidden = true), 1400);
}
function icon(id, active, label, key) {
  const button = $(id);
  if (button.classList.contains("active") === active) return;
  button.classList.toggle("active", active);
  button.setAttribute("aria-label", label);
  button.title = `${label} (${key})`;
}
function progress(slider) {
  slider.style.setProperty(
    "--progress",
    `${(100 * slider.value) / slider.max}%`,
  );
}
let idleTimer,
  lastCaption = 1;
function reveal() {
  const screen = $("screen");
  screen.classList.remove("idle");
  clearTimeout(idleTimer);
  idleTimer = setTimeout(() => {
    if (!v.paused && $("settings").hidden && !screen.querySelector(":active"))
      screen.classList.add("idle");
  }, 3000);
}
function settings(open) {
  $("settings").hidden = !open;
  $("gear").setAttribute("aria-expanded", open);
  reveal();
}
function bind() {
  const screen = $("screen"),
    slider = $("seek");
  screen.onpointermove = screen.onpointerup = screen.onfocusin = reveal;
  v.onplay = v.onpause = reveal;
  v.onplaying = () => (started = true);
  document.addEventListener("visibilitychange", update);
  $("gear").onclick = () => settings($("settings").hidden);
  document.addEventListener("pointerdown", (e) => {
    if (!$("settings").hidden && !e.target.closest("#settings,#gear,video"))
      settings(false);
  });
  $("join").onclick = play;
  $("play").onclick = toggle;
  let clickTimer, waking, touch, tap, feedbackTimer;
  v.onpointerdown = (e) => {
    touch = e.pointerType === "touch";
    waking = e.pointerType !== "mouse" && screen.classList.contains("idle");
  };
  v.onclick = (e) => {
    clearTimeout(clickTimer);
    if (!$("settings").hidden) return settings(false);
    if (touch) {
      const rect = v.getBoundingClientRect();
      const x = (e.clientX - rect.left) / rect.width;
      const side = x < 0.4 ? -1 : x > 0.6 ? 1 : 0;
      const now = performance.now();
      if (
        tap &&
        tap.media === media &&
        tap.side === side &&
        now - tap.at < 320
      ) {
        if (!side) {
          tap = null;
          return fullscreen();
        }
        tap.at = now;
        tap.seconds += 10;
        tap.position = Math.max(
          0,
          Math.min(media.duration, (tap.position ?? target()) + side * 10),
        );
        seek(tap.position);
        const feedback = $("seek-feedback");
        feedback.textContent = `${side > 0 ? "+" : "−"}${tap.seconds} s`;
        feedback.style.left = side > 0 ? "78%" : "22%";
        feedback.hidden = false;
        clearTimeout(feedbackTimer);
        feedbackTimer = setTimeout(() => (feedback.hidden = true), 700);
        return;
      }
      tap = { side, at: now, media, seconds: 0 };
      if (!waking) clickTimer = setTimeout(toggle, 320);
      return;
    }
    tap = null;
    if (waking) return reveal();
    if (e.detail === 2) fullscreen();
    else clickTimer = setTimeout(toggle, 260);
  };
  slider.onchange = () => seek(+slider.value);
  slider.oninput = () => {
    progress(slider);
    $("elapsed").textContent = time(+slider.value);
  };
  slider.onpointermove = (e) => {
    const rect = slider.getBoundingClientRect();
    const fraction = Math.max(
      0,
      Math.min(1, (e.clientX - rect.left) / rect.width),
    );
    const preview = $("preview");
    preview.hidden = false;
    preview.textContent = time(fraction * slider.max);
    preview.style.left = `clamp(44px, ${fraction * 100}%, 100% - 44px)`;
  };
  slider.onpointerleave = () => ($("preview").hidden = true);
  $("speed").onchange = (e) => send("speed", +e.target.value);
  $("prev").onclick = () => step(-1);
  $("next").onclick = () => step(1);
  $("mute").onclick = () => {
    if (!v.volume) volume(0.5);
    else v.muted = !v.muted;
  };
  $("volume").oninput = (e) => volume(+e.target.value);
  v.onvolumechange = () => {
    const silent = v.muted || !v.volume;
    $("volume").value = silent ? 0 : v.volume;
    progress($("volume"));
    icon("mute", silent, silent ? "Unmute" : "Mute", "M");
  };
  v.onvolumechange();
  $("captions").onclick = () => {
    const s = $("subs");
    s.selectedIndex = s.selectedIndex ? 0 : lastCaption;
    s.dispatchEvent(new Event("change"));
  };
  $("subs").addEventListener("change", () => {
    const selected = $("subs").selectedIndex;
    if (selected > 0) lastCaption = selected;
    $("captions").setAttribute("aria-pressed", selected > 0);
  });
  $("full").onclick = fullscreen;
  for (const event of ["fullscreenchange", "webkitfullscreenchange"])
    document.addEventListener(event, () => expanded(nativeScreen() === screen));
  const fit = $("fit");
  try {
    const saved = localStorage.getItem("lansync.fit");
    if (Array.from(fit.options).some((option) => option.value === saved))
      v.style.objectFit = fit.value = saved;
  } catch {}
  fit.onchange = applyFit;
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !$("settings").hidden) {
      settings(false);
      $("gear").focus();
      return;
    }
    if (
      e.key === "Escape" &&
      screen.classList.contains("expanded") &&
      !nativeScreen()
    )
      return expanded(false);
    if (
      $("player").hidden ||
      e.target.matches(
        "input:not([type=range]),select,textarea,[contenteditable]",
      ) ||
      e.altKey ||
      e.ctrlKey ||
      e.metaKey
    )
      return;
    if (e.key === " " && e.target.matches("button,summary")) return;
    if (e.target.matches("input") && e.key.startsWith("Arrow")) return;
    const fn = {
      " ": toggle,
      k: toggle,
      j: () => seek(target() - 10),
      l: () => seek(target() + 10),
      arrowleft: () => seek(target() - 5),
      arrowright: () => seek(target() + 5),
      arrowup: () => volume(v.volume + 0.05),
      arrowdown: () => volume(v.volume - 0.05),
      f: fullscreen,
      a: () => {
        fit.selectedIndex = (fit.selectedIndex + 1) % fit.options.length;
        applyFit();
      },
      m: () => $("mute").click(),
      c: () => $("captions").click(),
    }[e.key.toLowerCase()];
    if (fn) {
      e.preventDefault();
      reveal();
      fn();
    }
  });
}
document.addEventListener("DOMContentLoaded", bind);
function detach() {
  hls?.destroy();
  hls = null;
  v.onerror = v.onloadedmetadata = null;
  v.pause();
  v.removeAttribute("src");
  v.load();
}
export function unload() {
  sequence++;
  loading = true;
  waiting = 0;
  reported = started = false;
  lastSeek = state.seekRevision;
  blocked = false;
  media = null;
  clear();
  detach();
  $("join").hidden = true;
}
export async function load(id) {
  unload();
  const token = sequence;
  const item = items.find((m) => m.id === id);
  const info = await json("/api/info/" + id);
  if (token !== sequence || state.media !== id) return;
  media = Object.assign(item, info);
  $("title").textContent = item.title;
  $("seek").max = item.duration;
  $("total").textContent = time(item.duration);
  configure(media, () => start().catch(report));
  settings(false);
  lastCaption = 1;
  $("captions").disabled = !media.subtitles.length;
  $("captions").setAttribute("aria-pressed", false);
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
  if (hls || v.hasAttribute("src")) detach();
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
        // Target the same duration even when the byte-based default is shorter.
        maxBufferLength: bufferAhead,
        maxMaxBufferLength: bufferAhead,
        backBufferLength: 4,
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
  const slider = $("seek");
  if (!slider.matches(":active")) {
    $("elapsed").textContent = time(v.currentTime);
    slider.value = v.currentTime;
    progress(slider);
  }
  let buffered = 0;
  const ranges = v.buffered;
  for (let i = 0; i < ranges.length; i++)
    if (ranges.start(i) <= v.currentTime && ranges.end(i) >= v.currentTime) {
      buffered = ranges.end(i);
      break;
    }
  const ahead = Math.max(0, buffered - v.currentTime);
  slider.style.setProperty("--buffer", `${(100 * buffered) / media.duration}%`);
  icon("play", state.playing, state.playing ? "Pause" : "Play", "K");
  $("speed").value = state.speed;
  const stall = state.buffering.length > 0;
  const running = state.playing && !stall;
  const requestedSeek = state.seekRevision !== lastSeek;
  if (requestedSeek) {
    lastSeek = state.seekRevision;
    waiting = 0;
    reported = false;
  }
  if (!running && !v.paused) v.pause();
  if (
    v.readyState >= 1 &&
    !v.seeking &&
    (requestedSeek || !running || v.readyState >= 3) &&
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
  const watching = !document.hidden || document.pictureInPictureElement === v;
  if (
    watching &&
    state.playing &&
    !blocked &&
    v.readyState < 3 &&
    !v.ended &&
    !v.error
  ) {
    waiting ||= performance.now();
    if (
      started &&
      !reported &&
      !stall &&
      who !== undefined &&
      performance.now() - waiting > 1200
    ) {
      send("buffer");
      reported = true;
    }
  } else {
    if (reported || state.buffering.includes(who)) send("ready");
    reported = false;
    waiting = 0;
  }
  $("status").classList.toggle(
    "synced",
    !stall && !waiting && !blocked && Math.abs(drift) < 0.25,
  );
  $("status").textContent = stall
    ? state.buffering.includes(who)
      ? "Buffering on this device…"
      : `Waiting for ${state.buffering.length} viewer${state.buffering.length === 1 ? "" : "s"}…`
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
Buffered ahead: ${ahead.toFixed(1)} s${hls ? ` · target ${bufferAhead} s` : " · browser managed"}
Mode: ${mode === "direct" ? "Direct · browser decoder" : mode === "copy" ? "Video remux · " + media.codec : "Transcode · " + (stats.pipeline || "awaiting segment")}
Audio: ${a?.codec || "none"}${convert ? " → AAC stereo" : ""}
${stats.kbps ? `Video segment: ${stats.kbps} kb/s · ${stats.speed || ""}\n` : ""}${media.capabilities ? `Browser estimate: smooth ${media.capabilities.smooth}, efficient ${media.capabilities.powerEfficient}\n` : ""}Output: ${mode === "encode" ? "H.264" : media.codec}
Drift: ${Math.round(drift * 1000)} ms · RTT: ${rtt === undefined ? "—" : Math.round(rtt * 1000) + " ms"} · ${$("status").textContent}`;
}
setInterval(update, 200);
