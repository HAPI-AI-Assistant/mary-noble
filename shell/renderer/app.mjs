import { BusClient } from "./bus-client.mjs";
import { PlaybackController, shouldDeferHudAction } from "./playback-controller.mjs";
import { approvalCardModel } from "./approval-cards.mjs";
import { initialIndicatorState, reduceIndicatorState } from "./indicators.mjs";
import { initAvatar3D } from "./avatar3d.mjs";

const $ = (id) => document.getElementById(id);
const shell = globalThis.faceShell || null;
const playback = new PlaybackController({
  playerFactory(item) {
    const bytes = (() => {
      const raw = atob(item.event.data.wav_b64);
      const out = new Uint8Array(raw.length);
      for (let i = 0; i < raw.length; i += 1) out[i] = raw.charCodeAt(i);
      return out;
    })();
    const url = URL.createObjectURL(new Blob([bytes], { type: "audio/wav" }));
    const audio = new Audio(url);
    return {
      play: () => {
        avatar3d?.speak(item.event.data);
        return audio.play();
      },
      pause: () => { avatar3d?.stopSpeaking(); audio.pause(); },
      set onended(cb) { audio.onended = cb; },
      cleanup: () => { avatar3d?.stopSpeaking(); URL.revokeObjectURL(url); },
    };
  },
});
const approvals = new Map();
let preOfflineStatus = null;
let indicators = initialIndicatorState();
let client = null;
let mood = "neutral";
let compact = true;
let shellVisible = true;
let cursorPoint = null;
let avatarFrameActive = false;
let avatar3d = null;

function conn(text) { $("clink").textContent = text.toUpperCase(); }
function sub(text) { $("sub").textContent = text || ""; }
function setState(st) {
  indicators.status = st || indicators.status;
  $("state").textContent = indicators.status;
  $("cstate").textContent = indicators.status === "idle" ? "" : `${indicators.status.toUpperCase()}…`;
}

function addThought(text, tag = "core") {
  if (!text) return;
  const log = $("mind-log");
  const entry = document.createElement("div");
  entry.className = "entry";
  const meta = document.createElement("span");
  meta.className = "t";
  meta.textContent = `${new Date().toLocaleTimeString([], { hour12: false })} · ${tag}`;
  entry.append(meta, document.createTextNode(text));
  log.prepend(entry);
  while (log.children.length > 10) log.removeChild(log.lastChild);
}

function addMessage(who, text) {
  if (!text) return null;
  const box = $("conversation");
  const msg = document.createElement("div");
  msg.className = `msg ${who}`;
  const meta = document.createElement("span");
  meta.className = "meta";
  meta.textContent = `${who} · ${new Date().toLocaleTimeString([], { hour12: false })}`;
  msg.append(meta, document.createTextNode(text));
  box.append(msg);
  while (box.children.length > 80) box.removeChild(box.firstChild);
  box.scrollTop = box.scrollHeight;
  return msg;
}

function renderIndicators() {
  $("sense-state").textContent = indicators.sensesPausedByDenylist
    ? `paused · denylist${indicators.senseDetail ? ` · ${indicators.senseDetail}` : ""}`
    : indicators.senses;
  $("mic-state").textContent = indicators.micMutedByCallApp ? "muted · call app" : indicators.mic;
  $("model-state").textContent = indicators.model;
  $("brain-state").textContent = indicators.brain;
  $("cbrain").textContent = `BRAIN · ${indicators.brain}`;
  $("sense-dot").className = `dot${indicators.senses === "unknown" || indicators.senses === "off" ? " off" : indicators.sensesPausedByDenylist ? " warn" : ""}`;
  $("mic-dot").className = `dot${indicators.mic === "off" ? " off" : indicators.micMutedByCallApp ? " warn" : ""}`;
  const banner = $("banner");
  const parts = [];
  if (indicators.safeMode) parts.push("safe mode — actions unavailable");
  parts.push(...indicators.degraded);
  if (client?.syncExpired) parts.push("event replay expired — showing live events only");
  banner.hidden = parts.length === 0;
  banner.textContent = parts.join(" · ");
}

function upsertApproval(request) {
  if (!request?.id) return;
  approvals.set(request.id, request);
  renderApprovals();
}

function removeApproval(id, outcome) {
  if (!id) return;
  approvals.delete(id);
  if (outcome) addThought(`approval ${id.slice(0, 12)}… ${outcome}`, "approval");
  renderApprovals();
}

function appendList(parent, items, mapper) {
  const ul = document.createElement("ul");
  for (const item of items) {
    const li = document.createElement("li");
    li.textContent = mapper(item);
    ul.append(li);
  }
  parent.append(ul);
}

function labeledBlock(parent, label, text, className = "") {
  if (!text) return;
  const p = document.createElement("p");
  if (className) p.className = className;
  const span = document.createElement("span");
  span.className = "label";
  span.textContent = `${label}: `;
  p.append(span, document.createTextNode(text));
  parent.append(p);
}

function renderApprovals() {
  const root = $("approvals");
  root.textContent = "";
  $("approvals-empty").hidden = approvals.size > 0;
  for (const request of approvals.values()) {
    const model = approvalCardModel(request);
    const card = document.createElement("article");
    card.className = `approval${model.highAttention ? " high" : ""}`;
    card.dataset.approvalId = model.id;
    const h = document.createElement("h3");
    h.textContent = `${model.tier} · ${model.id.slice(0, 14)}…`;
    card.append(h);
    labeledBlock(card, "kernel", model.summaryPlain);
    if (model.facts.length) appendList(card, model.facts, (f) => `${f.label}: ${f.value}`);
    if (model.risks.length) appendList(card, model.risks, (r) => `${r.severity}: ${r.text}`);
    labeledBlock(card, "undo", model.undoHint);
    labeledBlock(card, "Mary says (not checked by the kernel)", model.marySays, "mary");
    const actions = document.createElement("div");
    actions.className = "actions";
    if (model.actionable) {
      const reason = document.createElement("input");
      reason.placeholder = "reason / requested changes (optional)";
      reason.setAttribute("aria-label", "approval reason or requested changes");
      const approve = document.createElement("button");
      approve.type = "button";
      approve.textContent = "approve";
      approve.addEventListener("click", () => void respondApproval(request, "approve", reason.value));
      const reject = document.createElement("button");
      reject.type = "button";
      reject.textContent = "reject";
      reject.addEventListener("click", () => void respondApproval(request, "reject", reason.value));
      const changes = document.createElement("button");
      changes.type = "button";
      changes.textContent = "ask changes";
      changes.addEventListener("click", () => void respondApproval(request, "changes_requested", reason.value, reason.value));
      actions.append(approve, reject, changes, reason);
    } else {
      const note = document.createElement("span");
      note.className = "muted";
      note.textContent = model.unavailableReason;
      actions.append(note);
      if (model.summonOnly) {
        const summon = document.createElement("button");
        summon.type = "button";
        summon.textContent = "summon approver";
        summon.addEventListener("click", () => void summonApprover());
        actions.append(summon);
      }
    }
    card.append(actions);
    root.append(card);
  }
}

async function respondApproval(request, decision, reason = "", changes = "") {
  if (!shell?.approvalRespond) return;
  addThought(`approval ${decision} sent through KUI`, "approval");
  const res = await shell.approvalRespond(request, decision, { reason, changes });
  if (!res?.ok) addThought(`approval response failed: ${res?.error || "unknown"}`, "approval");
}

async function summonApprover() {
  if (!shell?.summonApprover) return;
  const res = await shell.summonApprover();
  addThought(res?.ok ? "approver panel summoned" : `approver unavailable: ${res?.error || "unknown"}`, "approval");
}

function describeHudCommand(command) {
  if (!command?.action) return "unknown";
  return `${command.action}${command.preset ? ` ${command.preset}` : command.mode ? ` ${command.mode}` : ""}`;
}

async function executeHudCommand(command, meta = {}) {
  let result = { ok: false, error: "shell bridge unavailable" };
  if (shell?.controlHud) result = await shell.controlHud(command);
  addThought(`HUD · ${describeHudCommand(command)}${result?.ok ? "" : ` — rejected: ${result?.error || "unknown"}`}`, "shell");
  if (client) {
    const outcome = { command, result };
    if (meta.action_id) outcome.action_id = meta.action_id;
    if (meta.capability) outcome.capability = meta.capability;
    client.sendHudOutcome(outcome).catch(() => {});
  }
}

async function executePanelCommand(command, meta = {}) {
  let result = { ok: false, error: "shell bridge unavailable" };
  if (shell?.controlPanel) result = await shell.controlPanel(command);
  addThought(`PANEL · ${command.action}${command.id ? " " + command.id : ""}${result?.ok ? "" : ` — rejected: ${result?.error || "unknown"}`}`, "shell");
  if (client) {
    const outcome = { command, result };
    if (meta.action_id) outcome.action_id = meta.action_id;
    if (meta.capability) outcome.capability = meta.capability;
    client.sendPanelOutcome(outcome).catch(() => {});
  }
}

function handleHudCommand(command, meta = {}) {
  if (!command || command.action === "none") return;
  const action = typeof command.action === "string" ? command.action.trim().toLowerCase().replace(/[-\s]+/g, "_") : "";
  if (shouldDeferHudAction(action, playback.active())) {
    addThought(`HUD · ${describeHudCommand(command)} deferred until speech completes`, "shell");
    playback.whenIdle().then(() => void executeHudCommand(command, meta));
    return;
  }
  void executeHudCommand(command, meta);
}

function handleBusEvent(event) {
  indicators = reduceIndicatorState(indicators, event);
  renderIndicators();
  switch (event.topic) {
    case "system.hello":
      conn("link: established");
      addThought("bus hello received", "bus");
      break;
    case "status.state":
      setState(event.data?.state);
      break;
    case "turn.started":
      playback.beginTurn(event.turn);
      addThought(`turn started · ${event.data?.input || "user input"}`, "turn");
      break;
    case "turn.thought":
      addThought(event.data?.text, "thought");
      break;
    case "turn.say":
      addMessage("mary", event.data?.text);
      sub(event.data?.text);
      break;
    case "proactive.speak":
      addMessage("mary", event.data?.text);
      sub(event.data?.text);
      break;
    case "turn.mood":
      mood = event.data?.mood || "neutral";
      avatar3d?.setMood(mood);
      break;
    case "turn.uncertainty":
      addThought(`uncertain: ${event.data?.what || "unspecified"}`, "uncertainty");
      break;
    case "turn.completed":
      if (event.data?.fallback || event.data?.responder === "deterministic-fallback") {
        addThought("honest fallback: model path did not produce this answer", "degraded");
      }
      setState("idle");
      break;
    case "turn.failed":
      addThought(event.data?.error || "turn failed", "turn");
      setState("idle");
      break;
    case "voice.tts.audio":
      playback.enqueue(event);
      break;
    case "voice.tts.done":
      addThought(`tts stream complete · ${event.data?.sentences || 0} sentence(s)`, "voice");
      break;
    case "user.barge_in":
      playback.stop("barge-in event");
      setState("listening");
      break;
    case "approval.requested":
      upsertApproval(event.data);
      break;
    case "approval.decided":
      removeApproval(event.data?.approval_id, event.data?.decision);
      break;
    case "approval.expired":
      removeApproval(event.data?.approval_id, "expired");
      break;
    case "sense.indicator":
    case "voice.mic":
    case "system.health":
      break;
    case "task.created":
      addThought(`task started: ${event.data?.request || "unnamed"}`, "task");
      break;
    case "task.progress":
      if (event.data?.status_line) addThought(event.data.status_line, "task");
      break;
    case "task.completed":
      addThought("task completed", "task");
      break;
    case "task.failed":
      addThought(`task failed: ${event.data?.error || "unknown"}`, "task");
      break;
    case "task.cancelled":
      addThought("task cancelled", "task");
      break;
    case "action.proposed":
      addThought(`action proposed: ${event.data?.capability || "unknown capability"}`, "action");
      break;
    case "action.result":
      addThought(`action ${event.data?.status || "finished"}: ${event.data?.summary || event.data?.capability || ""}`, "action");
      break;
    case "ui.hud.command": {
      const wrapped = event.data?.command ? event.data : { command: event.data };
      handleHudCommand(wrapped.command, wrapped);
      break;
    }
    case "ui.panel.command": {
      const wrapped = event.data?.command ? event.data : { command: event.data };
      void executePanelCommand(wrapped.command, wrapped);
      break;
    }
    default:
      break;
  }
}

async function bootBus() {
  if (!shell?.getBusToken) {
    conn("link: unavailable");
    $("banner").hidden = false;
    $("banner").textContent = "faceShell preload unavailable — plain browser tabs cannot drive Mary";
    return;
  }
  const token = await shell.getBusToken();
  const cfg = shell.getBusConfig ? await shell.getBusConfig() : { host: location.hostname || "127.0.0.1", port: location.port || 8000 };
  const host = location.hostname || cfg.host || "127.0.0.1";
  const port = location.port || cfg.port || 8000;
  const url = `ws://${host}:${port}/bus`;
  client = new BusClient({
    url,
    token,
    onEvent: handleBusEvent,
    onState: (s) => {
      const linkEl = $("link-state");
      if (s.state === "connected") {
        conn("link: established");
        if (linkEl) linkEl.textContent = "online";
        if (indicators.status === "offline") setState(preOfflineStatus || "idle");
      } else if (s.state === "connecting") {
        conn("link: syncing…");
        if (linkEl) linkEl.textContent = "syncing";
      } else if (s.state === "offline") {
        conn("link: severed");
        if (linkEl) linkEl.textContent = "offline";
      } else if (s.state === "degraded") {
        conn("link: degraded");
        if (linkEl) linkEl.textContent = "degraded";
      }
      if (s.state === "offline" && indicators.status !== "offline") {
        preOfflineStatus = indicators.status;
        setState("offline");
      }
    },
  });
  client.connect();
}

async function submitText(event) {
  event.preventDefault();
  const input = $("input");
  const text = input.value.trim();
  if (!text || !client) return;
  input.value = "";
  addMessage("user", text);
  if (playback.active()) {
    playback.stop("typed interruption");
    client.sendBargeIn().catch(() => {});
  }
  setState("thinking");
  try {
    await client.sendUserText(text);
  } catch (error) {
    setState("idle");
    addThought(`send failed: ${error.message}`, "bus");
    sub("bus send failed — reconnecting");
  }
}

function applyColors(colors) {
  if (!colors) return;
  document.documentElement.style.setProperty("--primary", colors.primary || "#00f3ff");
  document.documentElement.style.setProperty("--secondary", colors.secondary || "#ff2bd6");
}

function resizeCanvas(canvas) {
  const rect = canvas.getBoundingClientRect();
  const ratio = globalThis.devicePixelRatio || 1;
  const w = Math.max(2, Math.round(rect.width * ratio));
  const h = Math.max(2, Math.round(rect.height * ratio));
  if (canvas.width !== w || canvas.height !== h) {
    canvas.width = w;
    canvas.height = h;
  }
}

function drawAvatar(ts) {
  if (avatar3d) { avatarFrameActive = false; return; }
  const canvas = $("avatar");
  resizeCanvas(canvas);
  const ctx = canvas.getContext("2d");
  const w = canvas.width;
  const h = canvas.height;
  ctx.clearRect(0, 0, w, h);
  const cx = w / 2;
  const cy = h * 0.48;
  const scale = Math.min(w, h) / 260;
  const pulse = 1 + Math.sin(ts / 700) * 0.018;
  const primary = getComputedStyle(document.documentElement).getPropertyValue("--primary").trim() || "#00f3ff";
  const secondary = getComputedStyle(document.documentElement).getPropertyValue("--secondary").trim() || "#ff2bd6";
  ctx.save();
  ctx.translate(cx, cy);
  ctx.scale(scale * pulse, scale * pulse);
  ctx.lineWidth = 2.2;
  ctx.strokeStyle = primary;
  ctx.shadowColor = primary;
  ctx.shadowBlur = 16;
  ctx.globalAlpha = 0.92;
  ctx.beginPath();
  ctx.ellipse(0, 0, 72, 88, 0, 0, Math.PI * 2);
  ctx.stroke();
  ctx.globalAlpha = 0.55;
  for (let i = 0; i < 4; i += 1) {
    ctx.beginPath();
    ctx.ellipse(0, 0, 82 + i * 11, 98 + i * 8, 0, Math.PI * 0.12, Math.PI * (0.72 + i * 0.08));
    ctx.stroke();
  }
  ctx.globalAlpha = 1;
  const gazeX = cursorPoint ? Math.max(-9, Math.min(9, (cursorPoint.x - w / 2) / 80)) : Math.sin(ts / 1600) * 5;
  const gazeY = cursorPoint ? Math.max(-6, Math.min(6, (cursorPoint.y - h / 2) / 100)) : Math.cos(ts / 1900) * 3;
  ctx.shadowBlur = 10;
  for (const x of [-29, 29]) {
    ctx.beginPath();
    ctx.ellipse(x, -18, 14, mood === "sleep" ? 2 : 9, 0, 0, Math.PI * 2);
    ctx.stroke();
    ctx.fillStyle = primary;
    ctx.beginPath();
    ctx.arc(x + gazeX, -18 + gazeY, 3.2, 0, Math.PI * 2);
    ctx.fill();
  }
  ctx.strokeStyle = secondary;
  ctx.shadowColor = secondary;
  ctx.beginPath();
  const smile = mood === "happy" ? 13 : mood === "sad" ? -8 : 7;
  ctx.moveTo(-23, 34);
  ctx.quadraticCurveTo(0, 34 + smile, 23, 34);
  ctx.stroke();
  ctx.restore();

  ctx.globalAlpha = 0.13;
  ctx.strokeStyle = primary;
  for (let y = 0; y < h; y += 18) {
    ctx.beginPath();
    ctx.moveTo(0, y + ((ts / 60) % 18));
    ctx.lineTo(w, y + ((ts / 60) % 18));
    ctx.stroke();
  }
  ctx.globalAlpha = 1;
  if (shellVisible && avatarFrameActive) requestAnimationFrame(drawAvatar);
  else avatarFrameActive = false;
}

function syncAvatarPower() {
  if (!shellVisible || avatarFrameActive) return;
  avatarFrameActive = true;
  requestAnimationFrame(drawAvatar);
}

function bootShellHooks() {
  if (!shell) return;
  shell.getMode?.().then((m) => {
    compact = m === "compact";
    document.body.classList.toggle("compact", compact);
    avatar3d?.setCompact(compact);
  });
  shell.getColors?.().then(applyColors);
  shell.onMode?.((m) => {
    compact = m === "compact";
    document.body.classList.toggle("compact", compact);
    avatar3d?.setCompact(compact);
    syncAvatarPower();
  });
  shell.onColors?.(applyColors);
  shell.onFocusInput?.(() => $("input").focus());
  shell.onCursor?.((p) => { cursorPoint = p; avatar3d?.lookAt(p, $("avatar")); });
  shell.onVisibility?.((visible) => {
    shellVisible = visible;
    if (visible) syncAvatarPower();
  });
  $("expand").addEventListener("click", () => shell.setMode?.("expanded"));
  $("collapse").addEventListener("click", () => shell.setMode?.("compact"));
  document.body.addEventListener("pointerdown", () => shell.activate?.());
}

$("inputbar").addEventListener("submit", (event) => {
  void submitText(event);
});
$("input").addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    event.currentTarget.blur();
  }
});

bootShellHooks();
shell?.setGazeMode?.("cursor");
renderIndicators();
renderApprovals();
void bootBus();
void initAvatar3D({ compact }).then((controller) => {
  avatar3d = controller;
  if (controller) {
    const canvas = $("avatar");
    if (canvas) canvas.style.display = "none";
  } else {
    syncAvatarPower();
  }
});
setTimeout(() => $("input").focus(), 200);
