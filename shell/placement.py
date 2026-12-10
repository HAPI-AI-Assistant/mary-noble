#!/usr/bin/env python3
"""spec/20 adaptive window placement engine, geometry-first v1 (Q52/53/54 decided 2026-12-10).

Polls HOVER panels + yabai window geometry, and re-arranges panels into free screen space:
- a panel overlapped by your windows moves to the largest free rectangle (animated, via the
  control API /move primitive)
- if no free rectangle fits it, it docks to the right screen edge
- a docked panel auto-undocks when free space reappears (Q54)
- a panel you moved by hand is left alone for a cooling-off period
- every automatic move is appended with its reason to placement-log.jsonl (decision logging)
"""

import json
import os
import subprocess
import time
import urllib.request

BASE = "http://127.0.0.1:" + os.environ.get("FACE_CONTROL_PORT", "8791")
TOKEN_PATH = os.path.expanduser(
    os.environ.get("FACE_CONTROL_TOKEN_FILE", "~/Library/Application Support/FACE HUD/control.token")
)
LOG_PATH = os.path.expanduser(
    os.environ.get("FACE_PLACEMENT_LOG", "~/Library/Application Support/FACE HUD/placement-log.jsonl")
)
POLL_S = 2.0
OVERLAP_TRIGGER = 0.15  # move when more than 15% of the panel is covered
COOLDOWN_OWN_S = 4.0  # settle window after our own moves (animation); user resizes must trigger fast
COOLDOWN_USER_S = 600.0  # leave manually placed panels alone for 10 minutes
MIN_W, MIN_H = 240, 180
DOCK_W, DOCK_H = 300, 200


def token():
    env = os.environ.get("FACE_CONTROL_TOKEN")
    if env:
        return env.strip()
    return open(TOKEN_PATH).read().strip()


def api(route, payload=None, method=None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(
        BASE + route,
        data=data,
        method=method or ("POST" if data else "GET"),
        headers={"Authorization": f"Bearer {token()}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read())


def log(entry):
    entry["ts"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    with open(LOG_PATH, "a") as f:
        f.write(json.dumps(entry) + "\n")


def area(r):
    return max(0, r["width"]) * max(0, r["height"])


def intersect(a, b):
    x1, y1 = max(a["x"], b["x"]), max(a["y"], b["y"])
    x2, y2 = min(a["x"] + a["width"], b["x"] + b["width"]), min(a["y"] + a["height"], b["y"] + b["height"])
    if x2 <= x1 or y2 <= y1:
        return None
    return {"x": x1, "y": y1, "width": x2 - x1, "height": y2 - y1}


def subtract(rect, hole):
    """rect minus hole → up to 4 remaining rectangles (geometry-only free-space computation)."""
    if intersect(rect, hole) is None:
        return [rect]
    out = []
    rx2, ry2 = rect["x"] + rect["width"], rect["y"] + rect["height"]
    hx2, hy2 = hole["x"] + hole["width"], hole["y"] + hole["height"]
    if hole["y"] > rect["y"]:
        out.append({"x": rect["x"], "y": rect["y"], "width": rect["width"], "height": hole["y"] - rect["y"]})
    if hy2 < ry2:
        out.append({"x": rect["x"], "y": hy2, "width": rect["width"], "height": ry2 - hy2})
    if hole["x"] > rect["x"]:
        h = {
            "x": rect["x"],
            "y": max(rect["y"], hole["y"]),
            "width": hole["x"] - rect["x"],
            "height": min(ry2, hy2) - max(rect["y"], hole["y"]),
        }
        if h["height"] > 0:
            out.append(h)
    if hx2 < rx2:
        h = {
            "x": hx2,
            "y": max(rect["y"], hole["y"]),
            "width": rx2 - hx2,
            "height": min(ry2, hy2) - max(rect["y"], hole["y"]),
        }
        if h["height"] > 0:
            out.append(h)
    return [r for r in out if r["width"] >= 8 and r["height"] >= 8]


def free_rects(work, occupied):
    rects = [dict(work)]
    for occ in occupied:
        rects = [piece for r in rects for piece in subtract(r, occ)]
    return sorted(rects, key=area, reverse=True)


def occupied_windows():
    """All visible windows are obstacles (Adam 2026-12-10, superseding the focus-aware v1) —
    EXCEPT Stage-Manager-shelved ones: a window in the SM strip keeps its full-size frame but
    reports is-visible false on the current space, so it is shelved, not in use, and panels may
    cover it. Panels themselves never count."""
    try:
        out = subprocess.check_output(["yabai", "-m", "query", "--windows", "--space"], text=True, timeout=3)
        wins = json.loads(out)
    except (OSError, subprocess.SubprocessError, ValueError):
        return []
    frames = []
    for w in wins:
        if w.get("hidden") or w.get("minimized"):
            continue
        if w.get("app", "").startswith(("HOVER", "Electron")) and "HOVER //" in w.get("title", ""):
            continue
        if w.get("is-visible") is False:
            continue  # Stage-Manager-shelved: full frame but not composited — not an obstacle
        f = w.get("frame", {})
        frames.append(
            {
                "x": int(f.get("x", 0)),
                "y": int(f.get("y", 0)),
                "width": int(f.get("w", 0)),
                "height": int(f.get("h", 0)),
            }
        )
    return frames


def coverage(panel, occupied):
    cover = 0
    for occ in occupied:
        i = intersect(panel, occ)
        if i:
            cover += area(i)
    return cover / max(1, area(panel))


def near(a, b, tol=4):
    return (
        abs(a["x"] - b["x"]) <= tol
        and abs(a["y"] - b["y"]) <= tol
        and abs(a["width"] - b["width"]) <= tol
        and abs(a["height"] - b["height"]) <= tol
    )


STARTUP_GRACE_S = 8.0  # after (re)start, never confirm manual placement — in-flight animations settle first


def main():
    last_move = {}  # panel id -> time we last moved it
    manual_until = {}  # panel id -> leave-alone deadline after user placement
    prev_bounds = {}  # panel id -> bounds at the previous poll (manual-move detection)
    pending = {}  # panel id -> in-motion bounds awaiting stability confirmation
    expected = {}  # panel id -> target of the last move we commanded (animation end state)
    docked = {}  # panel id -> pre-dock bounds
    started = time.time()
    while True:
        try:
            wins = api("/windows")["windows"]
            disp = api("/displays")["displays"][0]
            work = disp["workArea"]
            occ = occupied_windows()
            free = free_rects(work, occ)
            for w in sorted(wins, key=lambda x: area(x["bounds"]), reverse=True):  # biggest panel first
                pid, b = w["id"], w["bounds"]
                now = time.time()
                if pid in manual_until and now < manual_until[pid]:
                    prev_bounds[pid] = dict(b)
                    continue
                if pid in last_move and now - last_move[pid] < COOLDOWN_OWN_S:
                    prev_bounds[pid] = dict(b)
                    continue
                prev_b = prev_bounds.get(pid)
                changed = prev_b is not None and not near(b, prev_b)
                if changed:
                    # in motion — animation or user drag, indistinguishable mid-flight.
                    # remember where it is now and keep hands off; judgment happens once it stops.
                    pending[pid] = dict(b)
                    prev_bounds[pid] = dict(b)
                    continue
                if pid in pending:
                    # motion stopped: stable for a full poll. manual placement only if the resting
                    # position is NOT where our own last command would have left it — a panel settling
                    # at its commanded target is our animation ending, not the user (spec §1).
                    del pending[pid]
                    exp = expected.get(pid)
                    ours = exp is not None and near(b, exp)
                    if not ours and now - started > STARTUP_GRACE_S:
                        manual_until[pid] = now + COOLDOWN_USER_S
                        log({"event": "manual_placement_detected", "window": pid, "cooldown_s": COOLDOWN_USER_S})
                        prev_bounds[pid] = dict(b)
                        continue
                # note: panels are not obstacles, so the free rects already include the space
                # under this panel — the best rect is always at least as good as where it sits
                target = None
                PAD = 10  # breathing room so panels read as floating, not tiled chrome
                for r in free:
                    if r["width"] >= MIN_W + 2 * PAD and r["height"] >= MIN_H + 2 * PAD:
                        # fluid: fill the available rectangle — this is the panel's share of free space
                        target = {
                            "x": r["x"] + PAD,
                            "y": r["y"] + PAD,
                            "width": r["width"] - 2 * PAD,
                            "height": r["height"] - 2 * PAD,
                        }
                        # cap: never grow beyond 60% of the work area in one dimension
                        target["width"] = min(target["width"], int(work["width"] * 0.6))
                        target["height"] = min(target["height"], int(work["height"] * 0.8))
                        break
                if pid in docked and target is not None:
                    # Q54: free space reappeared → auto-undock, restoring the pre-dock mode
                    prev = docked.pop(pid)
                    dest = target or {k: prev[k] for k in ("x", "y", "width", "height")}
                    try:
                        api("/fade-opacity", {"id": pid, "value": prev.get("fade_opacity", 0.05)})
                    except Exception:
                        pass
                    if prev.get("mode") and prev["mode"] != "compact":
                        try:
                            api("/mode", {"id": pid, "mode": prev["mode"]})
                        except Exception:
                            pass
                    api("/move", {"id": pid, **dest})
                    last_move[pid] = now
                    prev_bounds[pid] = dict(dest)
                    expected[pid] = dict(dest)
                    log({"event": "auto_undock", "window": pid, "to": dest, "reason": "free space reappeared"})
                    continue
                if pid in docked:
                    continue
                if target is not None:
                    gain = area(target) / max(1, area(b))
                    overlapped = coverage(b, occ) > OVERLAP_TRIGGER
                    fits_now = (
                        abs(b["x"] - target["x"]) < 8
                        and abs(b["y"] - target["y"]) < 8
                        and abs(b["width"] - target["width"]) < 12
                    )
                    if fits_now or (not overlapped and gain < 1.25):
                        prev_bounds[pid] = dict(b)
                        continue  # already filling well; growth hysteresis against oscillation
                    api("/move", {"id": pid, **target})
                    last_move[pid] = now
                    prev_bounds[pid] = dict(target)
                    expected[pid] = dict(target)
                    free = [piece for r in free for piece in subtract(r, target)]  # tile: next panel gets what is left
                    free.sort(key=area, reverse=True)
                    log(
                        {
                            "event": "rearrange",
                            "window": pid,
                            "to": target,
                            "reason": f"panel {coverage(b, occ):.0%} covered by your windows",
                        }
                    )
                else:
                    # no free rectangle fits → collapse to compact and park a small chip in the
                    # bottom-right corner: a docked panel must never cover the window you work in
                    docked[pid] = dict(b)
                    docked[pid]["mode"] = w.get("mode", "expanded")
                    docked[pid]["fade_opacity"] = w.get("fadeOpacity", 0.05)
                    try:
                        # docked panels melt to 10% — a default Mary may override upward when the
                        # content earns attention (she owns the fade level; the engine sets it once)
                        api("/fade-opacity", {"id": pid, "value": 0.1})
                        api("/mode", {"id": pid, "mode": "compact"})
                    except Exception:
                        pass
                    dest = {
                        "x": work["x"] + work["width"] - DOCK_W - 12,
                        "y": work["y"] + work["height"] - DOCK_H - 12,
                        "width": DOCK_W,
                        "height": DOCK_H,
                    }
                    api("/move", {"id": pid, **dest})
                    last_move[pid] = now
                    prev_bounds[pid] = dict(dest)
                    expected[pid] = dict(dest)
                    log(
                        {
                            "event": "edge_dock",
                            "window": pid,
                            "to": dest,
                            "reason": "no free rectangle fits → compact chip in corner",
                        }
                    )
        except Exception as e:
            log({"event": "engine_error", "error": f"{type(e).__name__}: {e}"[:200]})
        time.sleep(POLL_S)


if __name__ == "__main__":
    main()
