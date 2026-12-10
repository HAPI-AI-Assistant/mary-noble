const $ = (id) => document.getElementById(id);
const shell = window.hoverShell;
const view = $("view");
const urlInput = $("url");

let mode = "compact";
let ghost = false;
let fadeOpacity = 0.05;
let homeUrl = "https://duckduckgo.com";
let winId = "w?";

// --- helpers ---------------------------------------------------------------
function normalizeUrl(raw) {
  const s = raw.trim();
  if (!s) return null;
  if (/^https?:\/\//i.test(s)) return s;
  if (/^[a-z][a-z0-9+.-]*:/.test(s)) return null; // block non-http schemes
  return "https://" + s;
}

function domainOf(url) {
  try { return new URL(url).hostname.replace(/^www\./, ""); } catch { return "—"; }
}

function applyColors(colors) {
  if (!colors) return;
  document.documentElement.style.setProperty("--primary", colors.primary);
  document.documentElement.style.setProperty("--secondary", colors.secondary);
}

function setState(text) { $("cstate").textContent = text; }

function syncNav() {
  try {
    $("back").disabled = !view.canGoBack();
    $("fwd").disabled = !view.canGoForward();
  } catch { /* webview not ready yet */ }
}

function navigate(url) {
  if (!url) return;
  $("err").classList.remove("show");
  view.src = url;
}

// --- webview events ----------------------------------------------------------
view.addEventListener("did-start-loading", () => { setState("LOAD"); });
view.addEventListener("did-stop-loading", () => { setState(ghost ? "GHOST" : "IDLE"); syncNav(); });
view.addEventListener("did-navigate", (e) => {
  urlInput.value = e.url;
  $("cdomain").textContent = domainOf(e.url);
  shell?.navigated(e.url);
  syncNav();
});
view.addEventListener("did-navigate-in-page", (e) => {
  if (e.isMainFrame) { urlInput.value = e.url; shell?.navigated(e.url); }
});
view.addEventListener("did-fail-load", (e) => {
  if (e.errorCode === -3) return; // aborted — user navigated away
  $("err-msg").textContent = `▚ LOAD FAIL · ${e.errorDescription || e.errorCode} ▞`;
  $("err").classList.add("show");
  setState("ERR");
});
view.addEventListener("page-title-updated", (e) => {
  document.title = `HOVER // ${e.title}`;
});
// popups: open in this same panel instead of spawning windows
view.addEventListener("new-window", (e) => {
  if (/^https?:\/\//.test(e.url)) navigate(e.url);
});

$("err-retry").onclick = () => { $("err").classList.remove("show"); view.reload(); };

// --- nav bar ------------------------------------------------------------------
function submitUrl() {
  const url = normalizeUrl(urlInput.value);
  if (url) navigate(url);
  else urlInput.value = view.getURL() || "";
}
urlInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter") submitUrl();
  e.stopPropagation();
});
$("back").onclick = () => view.canGoBack() && view.goBack();
$("fwd").onclick = () => view.canGoForward() && view.goForward();
$("reload").onclick = () => view.reload();
$("home").onclick = () => navigate(homeUrl);

// --- chrome chips ----------------------------------------------------------------
$("close").onclick = () => shell?.closeWindow();
$("ghost").onclick = () => shell?.setGhost(!ghost);
$("mode").onclick = () => shell?.setMode(mode === "compact" ? "expanded" : "compact");

function applyGhost(g) {
  ghost = g;
  document.body.classList.toggle("ghost", g);
  $("ghost").classList.toggle("active", g);
  setState(g ? "GHOST" : "IDLE");
}

function applyFadeOpacity(o) {
  fadeOpacity = o;
  const pct = Math.round(o * 100);
  $("opacity").value = pct;
  $("opacity-label").textContent = pct + "%";
}

$("opacity").addEventListener("input", () => {
  shell?.setFadeOpacity(Number($("opacity").value) / 100);
});

// --- resize handles ----------------------------------------------------------------
if (shell) {
  for (const el of document.querySelectorAll(".rz")) {
    const dir = [...el.classList].find((c) => /^[nsew]{1,2}$/.test(c) && c !== "rz");
    el.addEventListener("mousedown", (e) => {
      e.preventDefault();
      shell.resizeStart(dir);
      const up = () => {
        shell.resizeEnd();
        document.removeEventListener("mouseup", up, true);
      };
      document.addEventListener("mouseup", up, true);
    });
  }
  // safety: if the window loses focus mid-drag, end the resize
  window.addEventListener("blur", () => shell.resizeEnd());
}

// --- shell wiring ------------------------------------------------------------------
(async () => {
  if (!shell) {
    // plain-browser fallback: just load the home page
    navigate(homeUrl);
    return;
  }
  document.body.classList.add("shell");
  const st = await shell.getState();
  if (st) {
    winId = st.id;
    mode = st.mode;
    homeUrl = st.homeUrl || homeUrl;
    applyColors(st.colors);
    applyFadeOpacity(st.fadeOpacity != null ? st.fadeOpacity : 0.05);
    applyGhost(Boolean(st.ghost));
  }
  document.body.classList.toggle("compact", mode === "compact");
  $("callsign").textContent = `HOVER · ${winId.toUpperCase()}`;
  $("mode").textContent = mode === "compact" ? "⤢" : "⤡";
  $("mode").title = mode === "compact" ? "expand" : "collapse to hud";

  document.addEventListener("pointerdown", () => shell.activate(), true);

  shell.onMode((m) => {
    mode = m;
    document.body.classList.toggle("compact", m === "compact");
    $("mode").textContent = m === "compact" ? "⤢" : "⤡";
  });
  shell.onColors(applyColors);
  shell.onGhost(applyGhost);
  shell.onFadeOpacity(applyFadeOpacity);
  shell.onFocusInput(() => { urlInput.focus(); urlInput.select(); });
  shell.onNavigate((url) => navigate(url));

  // initial page
  const startUrl = st?.url || homeUrl;
  urlInput.value = startUrl;
  $("cdomain").textContent = domainOf(startUrl);
  navigate(startUrl);
})();
