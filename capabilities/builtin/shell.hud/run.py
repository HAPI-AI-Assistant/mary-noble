"""shell.hud worker: canonicalize the legacy HUD command contract.

The worker deliberately does not touch the window. Core dispatches the returned
canonical command onto the bus as ui.hud.command; the shell is the actuator and
reports ui.hud.outcome.
"""

import math

MOVE_PRESETS = ("top_left", "top_right", "bottom_left", "bottom_right", "center")
MODES = ("compact", "expanded")
ACTIONS = ("none", "move", "set_mode", "hide", "show", "quit", "reset_position")
MAX_COORDINATE = 10000
MAX_DELTA = 2000
MAX_REASON_CHARS = 120

_ACTION_ALIASES = {
    "noop": "none",
    "no_op": "none",
    "move_hud": "move",
    "position": "move",
    "reposition": "move",
    "close": "hide",
    "close_hud": "hide",
    "hide_hud": "hide",
    "show_hud": "show",
    "quit_app": "quit",
    "exit": "quit",
    "exit_app": "quit",
    "reset": "reset_position",
    "reset_hud_position": "reset_position",
    "mode": "set_mode",
}
_PRESET_ALIASES = {
    "topleft": "top_left",
    "top-left": "top_left",
    "top_left": "top_left",
    "topright": "top_right",
    "top-right": "top_right",
    "top_right": "top_right",
    "bottomleft": "bottom_left",
    "bottom-left": "bottom_left",
    "bottom_left": "bottom_left",
    "bottomright": "bottom_right",
    "bottom-right": "bottom_right",
    "bottom_right": "bottom_right",
    "center": "center",
    "centre": "center",
    "middle": "center",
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


def _none():
    return {"action": "none"}


def _present(raw, key):
    return key in raw and raw[key] is not None


def _bounded_int(value, limit):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value) or abs(value) > limit:
        return None
    return round(value)


def _canonical_token(value, aliases, allowed):
    if not isinstance(value, str):
        return None
    token = value.strip().lower().replace(" ", "_")
    token = aliases.get(token, token)
    return token if token in allowed else None


def _with_reason(command, raw):
    reason = raw.get("reason")
    if isinstance(reason, str) and reason.strip():
        command["reason"] = reason.strip()[:MAX_REASON_CHARS]
    return command


def _validate_move(raw):
    forms = []
    preset = absolute = relative = None
    if _present(raw, "preset"):
        preset = _canonical_token(raw.get("preset"), _PRESET_ALIASES, MOVE_PRESETS)
        if not preset:
            return _none()
        forms.append("preset")
    has_x, has_y = _present(raw, "x"), _present(raw, "y")
    if has_x or has_y:
        x, y = _bounded_int(raw.get("x"), MAX_COORDINATE), _bounded_int(raw.get("y"), MAX_COORDINATE)
        if x is None or y is None:
            return _none()
        absolute = {"x": x, "y": y}
        forms.append("absolute")
    has_dx, has_dy = _present(raw, "dx"), _present(raw, "dy")
    if has_dx or has_dy:
        dx = _bounded_int(raw.get("dx", 0), MAX_DELTA) if has_dx else 0
        dy = _bounded_int(raw.get("dy", 0), MAX_DELTA) if has_dy else 0
        if dx is None or dy is None or (dx == 0 and dy == 0):
            return _none()
        relative = {"dx": dx, "dy": dy}
        forms.append("relative")
    if len(forms) != 1:
        return _none()
    command = {"action": "move"}
    if preset:
        command["preset"] = preset
    elif absolute:
        command.update(absolute)
    else:
        command.update(relative)
    return _with_reason(command, raw)


def validate_hud_command(raw):
    if not isinstance(raw, dict):
        return _none()
    action = raw.get("action", "none")
    if not isinstance(action, str):
        return _none()
    action = action.strip().lower().replace("-", "_").replace(" ", "_")
    if action in ("expand", "collapse"):
        raw = {**raw, "mode": "expanded" if action == "expand" else "compact"}
        action = "set_mode"
    else:
        action = _ACTION_ALIASES.get(action, action)
    if action not in ACTIONS:
        return _none()
    if action == "none":
        return _none()
    if action == "move":
        return _validate_move(raw)
    if action == "set_mode":
        mode = _canonical_token(raw.get("mode"), _MODE_ALIASES, MODES)
        return _with_reason({"action": action, "mode": mode}, raw) if mode else _none()
    return _with_reason({"action": action}, raw)


async def run(ctx, args):
    command = validate_hud_command(args)
    if ctx.dry_run:
        if command["action"] == "none":
            ctx.dry_run_summary("malformed or empty HUD command; nothing would happen")
        else:
            ctx.dry_run_summary(f"would emit validated HUD command: {command['action']}")
    return {"command": command}
