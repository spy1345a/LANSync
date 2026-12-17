import { $, report } from "./library.js";
const video = document.querySelector("video");
let renderer,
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
  for (const id of ["delay", "size", "color"])
    $(id).onchange = () => display(m);
  display(m);
}
function clear() {
  version++;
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
export function display(m) {
  clear();
  const token = version,
    i = +$("subs").value,
    s = m.subtitles[i];
  const styled = ["ass", "ssa"].includes(s?.codec);
  $("delay").disabled = $("size").disabled = bitmap() >= 0;
  $("color").disabled = styled || bitmap() >= 0;
  if (!s || bitmap() >= 0) return;
  const url = `/tracks/${m.id}/sub/${i}`,
    delay = Math.max(-60, Math.min(60, +$("delay").value));
  const size = parseInt($("size").value) / 100;
  if (styled) {
    try {
      renderer = new SubtitlesOctopus({
        video,
        subUrl: url,
        timeOffset: -delay,
        fonts: m.fonts.map((_, j) => `/tracks/${m.id}/font/${j}`),
        workerUrl: "/static/vendor/subtitles-octopus-worker.js",
        legacyWorkerUrl: "/static/vendor/subtitles-octopus-worker-legacy.js",
        fallbackFont: "/static/vendor/default.woff2",
        onError: () => report("Styled subtitle renderer failed"),
      });
      renderer.canvas.style.transform = `scale(${size})`;
    } catch (e) {
      report(e);
    }
  } else {
    video.style.setProperty("--cue-size", `${size * 100}%`);
    video.style.setProperty("--cue-color", $("color").value);
    track = document.createElement("track");
    track.kind = "subtitles";
    track.src = url;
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
