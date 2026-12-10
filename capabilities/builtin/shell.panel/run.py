"""shell.panel worker: canonicalize the legacy HOVER browser-panel command contract.

The worker deliberately does not touch panels. Core dispatches the returned canonical
command onto the bus as ui.panel.command; the shell is the actuator (spec/09 §3.7,
P1.3 merge) and reports ui.panel.outcome. q/html resolution and open-dedupe are
execution-side concerns and live in the shell actuator, as in legacy server/browser.py.
"""

import re

ACTIONS = ("none", "open", "navigate", "close", "focus", "set_mode", "set_opacity", "list")
MODES = ("compact", "expanded")
MAX_REASON_CHARS = 120
MAX_URL_CHARS = 2000

_ACTION_ALIASES = {
    "noop": "none",
    "no_op": "none",
    "open_url": "open",
    "new": "open",
    "new_window": "open",
    "spawn": "open",
    "browse": "open",
    "goto": "navigate",
    "go_to": "navigate",
    "nav": "navigate",
    "load": "navigate",
    "shrink": "set_mode",
    "expand": "set_mode",
    "collapse": "set_mode",
    "windows": "list",
    "list_windows": "list",
}

_MODE_ALIASES = {
    "hud": "compact",
    "compact": "compact",
    "collapse": "compact",
    "collapsed": "compact",
    "console": "expanded",
    "expand": "expanded",
    "expanded": "expanded",
}

_URL_RE = re.compile(r"^https?://", re.IGNORECASE)
_ID_RE = re.compile(r"[a-z0-9_-]{1,40}")


def _none():
    return {"command": {"action": "none"}}


def _clean_url(raw):
    if not isinstance(raw, str):
        return None
    url = raw.strip()
    # Small models routinely drop the scheme ("example.com") — a bare host/path is
    # unambiguous intent, so canonicalize to https rather than binning the command.
    if url and "://" not in url and not url.startswith(("about:", "data:", "javascript:")):
        # …but only when it is host-shaped (has a dot or is localhost/an IP) — a bare
        # word is a search-ish hallucination, not a url.
        hostish = "." in url.split("/")[0] or url.split("/")[0].split(":")[0] in {"localhost", "127.0.0.1"}
        if not hostish:
            return None
        url = "https://" + url
    if len(url) > MAX_URL_CHARS or not _URL_RE.match(url) or any(c in url for c in " \t\r\n\"'"):
        return None
    return url


def _clean_id(raw):
    value = raw.get("id")
    if not isinstance(value, str):
        return ""
    token = value.strip().lower()
    return token if _ID_RE.fullmatch(token) else ""


def _reason(raw):
    reason = raw.get("reason")
    if not isinstance(reason, str):
        return ""
    return reason.strip()[:MAX_REASON_CHARS]


def _with_reason(command, raw):
    reason = _reason(raw)
    if reason:
        command["reason"] = reason
    return command


async def run(ctx, args):
    raw = args if isinstance(args, dict) else {}
    command = _canonical(raw)
    if ctx.dry_run:
        ctx.dry_run_summary(f"would send panel command {command.get('action')}; nothing dispatched")
        return {"command": command}
    return {"command": command}


def _canonical(raw):
    if not isinstance(raw, dict):
        return {"action": "none"}
    action = raw.get("action", "none")
    if not isinstance(action, str):
        return {"action": "none"}
    action = action.strip().lower().replace("-", "_").replace(" ", "_")
    raw_action = action
    action = _ACTION_ALIASES.get(action, action)
    if action not in ACTIONS or action == "none":
        return {"action": "none"}

    if action in ("open", "navigate"):
        command = {"action": action}
        url = _clean_url(raw.get("url"))
        q = raw.get("q")
        if url:
            command["url"] = url
        elif isinstance(q, str) and q.strip():
            command["q"] = q.strip()[:200]
        else:
            return {"action": "none"}
        wid = _clean_id(raw)
        if wid:
            command["id"] = wid
        return _with_reason(command, raw)

    if action == "set_mode":
        mode = raw.get("mode")
        if isinstance(mode, str):
            mode = _MODE_ALIASES.get(mode.strip().lower())
        if not isinstance(mode, str) and raw_action in _MODE_ALIASES:
            mode = _MODE_ALIASES[raw_action]  # bare "expand"/"collapse" carries its own mode
        if mode not in MODES:
            return {"action": "none"}
        command = {"action": action, "mode": mode}
        wid = _clean_id(raw)
        if wid:
            command["id"] = wid
        return _with_reason(command, raw)

    if action in ("close", "focus"):
        command = {"action": action}
        wid = _clean_id(raw)
        if wid:
            command["id"] = wid
        return _with_reason(command, raw)

    if action == "set_opacity":
        value = raw.get("value", raw.get("opacity", raw.get("fade_opacity")))
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return {"action": "none"}
        if not 0.05 <= value <= 1.0:
            return {"action": "none"}
        command = {"action": action, "value": round(float(value), 2)}
        wid = _clean_id(raw)
        if wid:
            command["id"] = wid
        return _with_reason(command, raw)

    # list
    return _with_reason({"action": action}, raw)
