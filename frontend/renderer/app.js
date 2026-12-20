const bus = window.electronBus;

const state = {
  agent: { status: "idle", mode: "manual" },
  media: { audio: "stopped", video: "stopped" },
};

const el = {
  btnStart: document.getElementById("btn-start"),
  btnPause: document.getElementById("btn-pause"),
  btnReset: document.getElementById("btn-reset"),
  btnMode: document.getElementById("btn-mode"),
  btnAudio: document.getElementById("btn-audio"),
  btnVideo: document.getElementById("btn-video"),
  chkTop: document.getElementById("chk-top"),
  rngOpacity: document.getElementById("rng-opacity"),
  agentStatus: document.getElementById("agent-status"),
  connStatus: document.getElementById("conn-status"),
  latencyBadge: document.getElementById("latency-badge"),
  tokensBadge: document.getElementById("tokens-badge"),
  transcriptBox: document.getElementById("transcript-box"),
  hintBox: document.getElementById("hint-box"),
};

function applyChannelUpdate(channel, payload) {
  if (!payload) return;

  if (channel === "agent.state") {
    state.agent = { ...state.agent, ...payload };
    el.agentStatus.textContent = `agent: ${state.agent.status}`;
    el.btnMode.textContent = `Режим: ${state.agent.mode}`;
  } else if (channel === "media.status") {
    state.media = { ...state.media, ...payload };
    el.btnAudio.textContent = `Аудио: ${state.media.audio}`;
    el.btnVideo.textContent = `Видео: ${state.media.video}`;
  } else if (channel === "telemetry.metrics") {
    el.connStatus.textContent = payload.connected ? "core: online" : "core: ready";
    el.latencyBadge.textContent = `${payload.latency_ms ?? 0} ms`;
    el.tokensBadge.textContent = `tokens: ${payload.tokens_session ?? 0}`;
  } else if (channel === "stt.transcript_update") {
    el.transcriptBox.classList.remove("empty");
    el.transcriptBox.textContent = payload.text || "";
  } else if (channel === "ai.hint_update") {
    el.hintBox.classList.remove("empty");
    el.hintBox.textContent = payload.text || JSON.stringify(payload, null, 2);
  }
}

function applySnapshot(snapshot) {
  if (!snapshot) return;
  for (const [channel, payload] of Object.entries(snapshot)) {
    applyChannelUpdate(channel, payload);
  }
}

el.btnStart.addEventListener("click", () => {
  bus.publish("agent.control", { action: "start" });
});

el.btnPause.addEventListener("click", () => {
  bus.publish("agent.control", { action: "pause" });
});

el.btnReset.addEventListener("click", () => {
  bus.publish("agent.control", { action: "reset" });
});

el.btnMode.addEventListener("click", () => {
  const nextMode = state.agent.mode === "manual" ? "auto" : "manual";
  bus.publish("agent.control", { action: "set_mode", mode: nextMode });
});

el.btnAudio.addEventListener("click", () => {
  const nextAudio = state.media.audio === "active" ? "paused" : "active";
  bus.publish("media.status", { ...state.media, audio: nextAudio });
});

el.btnVideo.addEventListener("click", () => {
  const nextVideo = state.media.video === "active" ? "paused" : "active";
  bus.publish("media.status", { ...state.media, video: nextVideo });
});

el.chkTop.addEventListener("change", (event) => {
  bus.setAlwaysOnTop(event.target.checked);
});

el.rngOpacity.addEventListener("input", (event) => {
  bus.setOpacity(Number(event.target.value));
});

bus.onSnapshot(applySnapshot);
bus.onEvent((msg) => applyChannelUpdate(msg.channel, msg.payload));
bus.getSnapshot().then(applySnapshot);
