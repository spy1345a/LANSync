export let state = {},
  who,
  rtt;
let socket,
  offset,
  retry = 500,
  heard;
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
  socket = new WebSocket(
    `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`,
  );
  let revision = -1,
    samples = [];
  socket.onopen = () => {
    heard = now();
    retry = 500;
    send("ping", heard);
  };
  const ping = setInterval(() => {
    if (now() - heard > 12) socket.close();
    else send("ping", now());
  }, 2500);
  socket.onmessage = (e) => {
    const s = JSON.parse(e.data);
    heard = now();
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
  socket.onclose = () => {
    clearInterval(ping);
    label.textContent = "Offline · reconnecting…";
    label.className = "";
    setTimeout(() => connect(receive), retry);
    retry = Math.min(8000, retry * 2);
  };
}
