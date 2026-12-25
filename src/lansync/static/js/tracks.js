import { $, report } from "./library.js";
const video = document.querySelector("video");
let rendererScript;

// Plain captions need neither the libass worker nor the video's attached fonts.
function loadRenderer() {
  if (!rendererScript) {
    rendererScript = new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.src = "/static/vendor/subtitles-octopus.js";
      script.onload = resolve;
      script.onerror = () => {
        rendererScript = null;
        script.remove();
        reject(new Error("Could not load ASS renderer"));
      };
      document.head.append(script);
    });
  }
  return rendererScript;
}

let renderer,
  readyTimer,
  track,
  version = 0;
export function bitmap() {
  return $("subs").selectedOptions[0]?.dataset.bitmap === "true"
    ? +$("subs").value
    : -1;
}
export function configure(m, restart) {
  for (const [id, tracks] of [
    ["audio", m.audio],
    ["subs", m.subtitles],
  ]) {
    const menu = $(id);
    menu.replaceChildren();
    if (id === "subs" || !tracks.length)
      menu.add(new Option(id === "subs" ? "Off" : "No audio", -1));
    tracks.forEach((t, i) => {
      const image = ["dvd_subtitle", "hdmv_pgs_subtitle"].includes(t.codec);
      const text = [
        t.language,
        t.title,
        t.codec,
        t.channels && `${t.channels} ch`,
        t.default && "Default",
        image && "Burn-in",
      ]
        .filter(Boolean)
        .join(" · ");
      const option = new Option(text, i, false, id === "audio" && t.default);
      option.dataset.bitmap = image;
      menu.add(option);
    });
  }
  let burned = -1;
  $("audio").onchange = restart;
  $("subs").onchange = () => {
    if (burned !== bitmap()) {
      burned = bitmap();
      restart();
    }
    display(m);
  };
  for (const id of ["delay", "size", "color", "styles"])
    $(id).onchange = () => display(m);
  display(m);
}
export function clear() {
  version++;
  clearTimeout(readyTimer);
  if (renderer) {
    renderer.dispose();
    renderer = null;
  }
  if (track) {
    track.track.mode = "disabled";
    track.remove();
    track = null;
  }
}
export async function display(m) {
  clear();
  const token = version,
    i = +$("subs").value,
    s = m.subtitles[i];
  const ass = ["ass", "ssa"].includes(s?.codec);
  const styled = ass && $("styles").value === "styled";
  $("ass-mode").hidden = !ass;
  $("delay").disabled = $("size").disabled = bitmap() >= 0;
  $("color").disabled = styled || bitmap() >= 0;
  if (!s || bitmap() >= 0) return;
  const url = `/tracks/${m.id}/sub/${i}`,
    delay = Math.max(-60, Math.min(60, +$("delay").value));
  const size = parseInt($("size").value) / 100;
  if (styled) {
    function fallback() {
      if (token !== version) return;
      $("styles").value = "plain";
      display(m);
    }
    try {
      await loadRenderer();
      if (token !== version) return;
      const response = await fetch(url);
      if (!response.ok) throw Error("Cannot extract ASS subtitles");
      const script = await response.text();
      if (token !== version) return;
      if (!script.trim()) throw Error("Empty ASS track");
      // Scale style fonts, not the canvas: moving the bottom edge clips dialogue.
      const subContent =
        size === 1
          ? script
          : script.replace(
              /^(Style:\s*[^,\r\n]*,[^,\r\n]*,\s*)(\d+(?:\.\d+)?)/gim,
              (_, prefix, points) => prefix + Number(points) * size,
            );
      renderer = new SubtitlesOctopus({
        video,
        subContent,
        timeOffset: -delay,
        fonts: m.fonts.map((_, j) => `/tracks/${m.id}/font/${j}`),
        workerUrl: "/static/vendor/subtitles-octopus-worker.js",
        legacyWorkerUrl: "/static/vendor/subtitles-octopus-worker-legacy.js",
        fallbackFont: "/static/vendor/default.woff2",
        onReady: () => {
          if (token === version) clearTimeout(readyTimer);
        },
        onError: () => {
          if (token !== version) return;
          // Octopus disposes its own worker and canvas after this callback.
          renderer = null;
          fallback();
        },
      });
      // A track selected mid-playback or while paused missed the initial events.
      renderer.setRate(video.playbackRate);
      renderer.setIsPaused(video.paused, video.currentTime - delay);
      readyTimer = setTimeout(fallback, 20000);
    } catch {
      fallback();
    }
  } else {
    video.style.setProperty("--cue-size", `${size * 100}%`);
    video.style.setProperty("--cue-color", $("color").value);
    track = document.createElement("track");
    track.kind = "subtitles";
    track.src = ass ? `${url}?plain=true` : url;
    track.onerror = () => {
      if (version === token) report("Unsupported or damaged subtitle track");
    };
    track.onload = () => {
      if (token !== version) return;
      for (const c of Array.from(track.track.cues)) {
        c.startTime += delay;
        c.endTime += delay;
      }
    };
    video.append(track);
    track.track.mode = "showing";
  }
}
