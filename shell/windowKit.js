// Shared window mechanics for every floating window Mary owns (HUD avatar + web panels).
// Dedupe of the legacy Face/desktop and HOVER recipes — both window kinds use this.
const { screen, app } = require("electron");

// macOS silently drops NSWindowCollectionBehaviorCanJoinAllSpaces when the flag
// is applied before first show, and resets it on some show/hide cycles — re-assert
// on show and on a timer per window. Corrects only actually-wrong flags: re-applying
// blindly every few seconds churns macOS activation and steals focus mid-typing.
let dockRestored = false;
function assertSpaceFlags(win) {
  if (!win || win.isDestroyed()) return;
  if (!win.isAlwaysOnTop()) win.setAlwaysOnTop(true, "screen-saver");
  if (typeof win.isVisibleOnAllWorkspaces !== "function" || !win.isVisibleOnAllWorkspaces()) {
    win.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true });
    // visibleOnFullScreen flips the process to accessory/UIElement; restore focusability once.
    dockRestored = false;
  }
  // must be applied after the workspace flags, never in the constructor —
  // otherwise macOS never grants FullScreenAuxiliary (electron#36364)
  if (win.isFullScreenable && win.isFullScreenable()) win.setFullScreenable(false);
  if (!dockRestored) {
    app.dock?.show();
    dockRestored = true;
  }
}

function activateWindow(win) {
  if (!win || win.isDestroyed()) return;
  app.focus({ steal: true });
  win.show();
  win.focus();
  win.webContents.focus();
}

const SWATCHES = [
  ["Cyan", "#00F3FF"], ["Magenta", "#FF2BD6"], ["Amber", "#FFB000"],
  ["Red", "#FF3B3B"], ["Violet", "#8B5CF6"], ["Green", "#39FF6A"],
];
const COLOR_LABELS = { primary: "Primary (frame / callsign)", secondary: "Secondary (status readout)" };

module.exports = { assertSpaceFlags, activateWindow, SWATCHES, COLOR_LABELS };
