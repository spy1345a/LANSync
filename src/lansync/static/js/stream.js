const video = document.querySelector("video");
export async function choose(m, audio, burn) {
  if (burn >= 0) return "encode";
  const level = (m.level || 40).toString(16).padStart(2, "0");
  const profile =
    {
      Baseline: "42",
      "Constrained Baseline": "42",
      Main: "4d",
      High: "64",
      "High 10": "6e",
    }[m.profile] || "64";
  const codec = {
    h264: `avc1.${profile}00${level}`,
    hevc: "hvc1.1.6.L93.B0",
    vp9: "vp09.00.10.08",
    vp8: "vp8",
    av1: "av01.0.04M.08",
  }[m.codec];
  const webm = m.format === "webm";
  const mime = webm ? "video/webm" : "video/mp4";
  const type = `${mime}; codecs="${codec}"`;
  let supported = !!codec && !!video.canPlayType(type);
  if (supported && navigator.mediaCapabilities) {
    try {
      const result = await navigator.mediaCapabilities.decodingInfo({
        type: "file",
        video: {
          contentType: type,
          width: m.width,
          height: m.height,
          bitrate: m.bitrate || 5000000,
          framerate: m.fps || 24,
        },
      });
      m.capabilities = result;
      supported = result.supported;
    } catch {}
  }
  const a = m.audio[audio];
  const ac = {
    aac: "mp4a.40.2",
    opus: "opus",
    vorbis: "vorbis",
    mp3: "mp3",
    flac: "flac",
    ac3: "ac-3",
    eac3: "ec-3",
  }[a?.codec];
  const audioOK =
    !a || (ac && video.canPlayType(`${mime}; codecs="${codec}, ${ac}"`));
  if (
    supported &&
    audioOK &&
    m.audio.length <= 1 &&
    ["mp4", "mov", "m4v", "webm"].includes(m.format)
  )
    return "direct";
  return supported && ["h264", "hevc"].includes(m.codec) ? "copy" : "encode";
}
