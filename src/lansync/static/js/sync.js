export let state = {},
  who,
  rtt;
let socket, offset;
const now = () => performance.now() / 1000;
export function target() {
  return (
    state.position +
    (state.playing && !state.buffering.length
      ? Math.max(0, now() + offset - state.at) * state.speed
      : 0)
  );
}
export function send(op, value) {
  if (socket?.readyState === 1)
    socket.send(
      JSON.stringify({
        op,
        value,
        media: state.media,
        revision: state.revision,
      }),
    );
}
export function connect(receive) {
  const label = document.getElementById("connection");
  // Stable across socket retries, unique to this page (including cloned tabs).
  const tab = crypto.getRandomValues(new Uint32Array(4)).join("-");
  let retry = 500,
    timer,
    ping;
  function open() {
    if (socket) return;
    const ws = (socket = new WebSocket(
      `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws?tab=${tab}`,
    ));
    let revision = -1,
      heard = now(),
      samples = [];
    ws.onopen = () => {
      if (socket !== ws) return;
      heard = now();
      send("ping", heard);
    };
    ping = setInterval(() => {
      if (now() - heard > 12) disconnected();
      else send("ping", now());
    }, 2500);
    ws.onmessage = (e) => {
      if (socket !== ws) return;
      const s = JSON.parse(e.data);
      heard = now();
      retry = 500;
      if ("pong" in s) {
        who = s.who;
        samples.push([heard - s.pong, s.now - (heard + s.pong) / 2]);
        if (samples.length > 8) samples.shift();
        [rtt, offset] = samples.reduce((a, b) => (a[0] < b[0] ? a : b));
      } else if (s.revision > revision) {
        const first = revision === -1;
        revision = s.revision;
        if (!samples.length) offset = s.at - heard;
        state = s;
        label.textContent = `Online · ${s.viewers} viewer${s.viewers === 1 ? "" : "s"}`;
        label.className = "online";
        receive(first);
      }
    };
    function disconnected(event) {
      if (socket !== ws) return;
      stop();
      label.className = "";
      if (event?.code === 4001) {
        label.textContent = "Connection replaced";
        return;
      }
      label.textContent = "Offline · reconnecting…";
      timer = setTimeout(open, retry);
      retry = Math.min(8000, retry * 2);
    }
    ws.onclose = disconnected;
  }
  function stop() {
    clearTimeout(timer);
    clearInterval(ping);
    const old = socket;
    socket = who = rtt = undefined;
    old?.close();
  }
  window.addEventListener("pagehide", () => {
    stop();
    state = {};
  });
  window.addEventListener("pageshow", (event) => {
    if (event.persisted) open();
  });
  open();
}
