const fs = require("fs");
const path = require("path");
const { app } = require("electron");

const FILE = path.join(app.getPath("userData"), "state.json");

const DEFAULTS = {
  version: 1,
  window: { x: null, y: null },
  colors: { primary: "#00F3FF", secondary: "#FF2BD6" },
};

function load() {
  try {
    return { ...DEFAULTS, ...JSON.parse(fs.readFileSync(FILE, "utf8")) };
  } catch {
    return JSON.parse(JSON.stringify(DEFAULTS));
  }
}

function save(patch) {
  const state = load();
  Object.assign(state, patch);
  fs.mkdirSync(path.dirname(FILE), { recursive: true });
  fs.writeFileSync(FILE, JSON.stringify(state, null, 2));
}

module.exports = { load, save };
