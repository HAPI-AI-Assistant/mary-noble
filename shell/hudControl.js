// Pure validation and geometry for the avatar's narrow HUD self-control surface.

const MOVE_PRESETS = new Set(["top_left", "top_right", "bottom_left", "bottom_right", "center"]);
const MODES = new Set(["compact", "expanded"]);
const ACTIONS = new Set(["none", "move", "set_mode", "hide", "show", "quit", "reset_position"]);
const MAX_COORDINATE = 10000;
const MAX_DELTA = 2000;

const ACTION_ALIASES = {
  noop: "none",
  no_op: "none",
  move_hud: "move",
  position: "move",
  reposition: "move",
  close: "hide",
  close_hud: "hide",
  hide_hud: "hide",
  show_hud: "show",
  quit_app: "quit",
  exit: "quit",
  exit_app: "quit",
  reset: "reset_position",
  reset_hud_position: "reset_position",
  mode: "set_mode",
};

const PRESET_ALIASES = {
  topleft: "top_left",
  "top-left": "top_left",
  top_right: "top_right",
  topright: "top_right",
  "top-right": "top_right",
  bottomleft: "bottom_left",
  "bottom-left": "bottom_left",
  bottomright: "bottom_right",
  "bottom-right": "bottom_right",
  centre: "center",
  middle: "center",
};

const MODE_ALIASES = {
  hud: "compact",
  collapse: "compact",
  collapsed: "compact",
  console: "expanded",
  expand: "expanded",
};

function boundedInt(value, limit) {
  if (typeof value !== "number" || !Number.isFinite(value) || Math.abs(value) > limit) return null;
  return Math.round(value);
}

function present(raw, key) {
  return Object.prototype.hasOwnProperty.call(raw, key) && raw[key] !== null && raw[key] !== undefined;
}

function canonicalToken(value, aliases, allowed) {
  if (typeof value !== "string") return null;
  const key = value.trim().toLowerCase().replace(/\s+/g, "_");
  const token = aliases[key] || key;
  return allowed.has(token) ? token : null;
}

function normalizeMove(raw) {
  const forms = [];
  let preset = null;
  let absolute = null;
  let relative = null;

  if (present(raw, "preset")) {
    preset = canonicalToken(raw.preset, PRESET_ALIASES, MOVE_PRESETS);
    if (!preset) return null;
    forms.push("preset");
  }

  const hasX = present(raw, "x");
  const hasY = present(raw, "y");
  if (hasX || hasY) {
    const x = boundedInt(raw.x, MAX_COORDINATE);
    const y = boundedInt(raw.y, MAX_COORDINATE);
    if (x === null || y === null) return null;
    absolute = { x, y };
    forms.push("absolute");
  }

  const hasDx = present(raw, "dx");
  const hasDy = present(raw, "dy");
  if (hasDx || hasDy) {
    const dx = hasDx ? boundedInt(raw.dx, MAX_DELTA) : 0;
    const dy = hasDy ? boundedInt(raw.dy, MAX_DELTA) : 0;
    if (dx === null || dy === null || (dx === 0 && dy === 0)) return null;
    relative = { dx, dy };
    forms.push("relative");
  }

  if (forms.length !== 1) return null;
  return { action: "move", ...(preset ? { preset } : absolute || relative) };
}

function normalizeCommand(raw) {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
  if (typeof raw.action !== "string") return null;
  const key = raw.action.trim().toLowerCase().replace(/[-\s]+/g, "_");
  if (key === "expand" || key === "collapse") {
    return normalizeCommand({ ...raw, action: "set_mode", mode: key === "expand" ? "expanded" : "compact" });
  }
  const action = ACTION_ALIASES[key] || key;
  if (!ACTIONS.has(action)) return null;
  if (action === "none") return { action };
  if (action === "move") return normalizeMove(raw);
  if (action === "set_mode") {
    const mode = canonicalToken(raw.mode, MODE_ALIASES, MODES);
    return mode ? { action, mode } : null;
  }
  return { action };
}

function clampPosition(x, y, bounds, workArea) {
  const width = Math.min(bounds.width, workArea.width);
  const height = Math.min(bounds.height, workArea.height);
  const minX = workArea.x;
  const minY = workArea.y;
  const maxX = Math.max(minX, workArea.x + workArea.width - width);
  const maxY = Math.max(minY, workArea.y + workArea.height - height);
  return {
    x: Math.min(maxX, Math.max(minX, Math.round(x))),
    y: Math.min(maxY, Math.max(minY, Math.round(y))),
  };
}

function targetPosition(command, bounds, workArea, margin = 24) {
  if (command.action !== "move") return null;
  const width = bounds.width;
  const height = bounds.height;
  let x = bounds.x;
  let y = bounds.y;

  if (command.preset) {
    const left = workArea.x + margin;
    const top = workArea.y + margin;
    const right = workArea.x + workArea.width - width - margin;
    const bottom = workArea.y + workArea.height - height - margin;
    const centerX = workArea.x + (workArea.width - width) / 2;
    const centerY = workArea.y + (workArea.height - height) / 2;
    const positions = {
      top_left: { x: left, y: top },
      top_right: { x: right, y: top },
      bottom_left: { x: left, y: bottom },
      bottom_right: { x: right, y: bottom },
      center: { x: centerX, y: centerY },
    };
    ({ x, y } = positions[command.preset]);
  } else if (typeof command.dx === "number" || typeof command.dy === "number") {
    x += command.dx || 0;
    y += command.dy || 0;
  } else {
    x = command.x;
    y = command.y;
  }

  return clampPosition(x, y, bounds, workArea);
}

module.exports = { normalizeCommand, targetPosition, clampPosition };
