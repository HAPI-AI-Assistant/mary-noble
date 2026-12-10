"""Doer planning (spec/03 §3.3): choose capability calls, never execute them directly.

P0.11 keeps the catalogue tiny (shell.echo/shell.hud). The model planner is tried
first; exact explicit grammar for those two diagnostic capabilities is only a
clearly-labelled degraded fallback when the model produces no valid action plan.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from core.roles.talker import _parse_output, normalize_mood
from core.schemas import validate

log = logging.getLogger(__name__)

CONTRACT = """You are the Doer of Mary Noble. You plan machine actions; you never execute them yourself.
Hard rules:
- Answer with ONE JSON object matching this schema exactly, nothing else:
  {"schema_version":1,"role":"doer","say":"...","mood":"neutral","thought":"...",
   "actions":[],"uncertainty":[],"status_line":"..."}
- actions: at most 2 objects {"capability":"...","args":{...},"why":"..."};
  use only capabilities from the supplied catalogue.
- Never emit handoff. Never claim an action is already done; say what you are about to do.
- If no catalogue capability fits, actions=[] and say what is missing.
- shell.echo args: {"text":"short text to echo"}. Use it only for explicit echo/diagnostic requests.
- shell.hud args: {"action":"move|set_mode|hide|show|reset_position|quit", optional preset/x/y/dx/dy/mode/reason}.
  HUD presets: top_left, top_right, bottom_left, bottom_right, center. Modes: compact, expanded.
"""


def why_with_user_quote(request: str, prefix: str) -> str:
    """BRN-033: user-initiated capability calls carry the user's words in `why` (bounded by schema)."""
    quote = " ".join(request.strip().split())[:150]
    text = f'{prefix} User said: "{quote}"'
    return text[:240]


def ensure_why_user_quote(action: dict[str, Any], request: str) -> None:
    why = str(action.get("why") or "User-requested action.").strip()
    quote = " ".join(request.strip().split())
    if quote and quote.lower() not in why.lower():
        why = why_with_user_quote(request, why[:80])
    action["why"] = why[:240] or "User-requested action."


def deterministic_actions(request: str, capabilities: set[str]) -> list[dict[str, Any]]:
    """Narrow P0.11 parser for the two smoke capabilities; not a general NLU layer."""
    text = request.strip()
    low = text.lower()
    actions: list[dict[str, Any]] = []
    if "shell.echo" in capabilities:
        m = re.search(r"\becho\b[:\s]*(.+)$", text, flags=re.IGNORECASE)
        if m:
            payload = m.group(1).strip().strip("\"'")[:500]
            if payload:
                actions.append(
                    {
                        "capability": "shell.echo",
                        "args": {"text": payload},
                        "why": why_with_user_quote(request, "Explicit echo diagnostic request."),
                    }
                )
    panel_req = re.search(r"\bopen\b(?:\s+\w+)?\s+panel(?:\s+with|\s+for)?\s*(.*)$", low) or re.search(
        r"\b(?:open|show)\s+(.+?)\s+in\s+a\s+panel\b", low
    )
    panel_intent = panel_req or re.search(r"\b(close|focus|bring|navigate)\b.*\bpanel\b", low) or re.search(
        r"\bpanel\b.*\bclose\b", low
    ) or re.search(r"\b(list|what|which)\b.*\bpanels?\b", low) or re.search(r"\bin\s+the\s+panel\b", low)
    if "shell.hud" in capabilities:
        args: dict[str, Any] | None = None
        if panel_intent:
            pass  # web-panel request, not HUD visibility
        elif re.search(r"\b(hide|close)\b.*\b(hud|window|panel)\b", low):
            args = {"action": "hide"}
        elif re.search(r"\b(show|open)\b.*\b(hud|window|panel)\b", low):
            args = {"action": "show"}
        elif re.search(r"\bexpand\b", low) and (
            re.search(r"\b(hud|window|panel|console)\b", low) or low.strip() == "expand"
        ):
            args = {"action": "set_mode", "mode": "expanded"}
        elif re.search(r"\b(collapse|compact)\b", low) and (
            re.search(r"\b(hud|window|panel|console)\b", low) or low.strip() in {"collapse", "compact"}
        ):
            args = {"action": "set_mode", "mode": "compact"}
        elif re.search(r"\breset\b.*\b(hud|window|position)\b", low):
            args = {"action": "reset_position"}
        elif re.search(r"\b(move|position)\b.*\b(hud|window|panel)\b", low):
            presets = {
                "top left": "top_left",
                "top right": "top_right",
                "bottom left": "bottom_left",
                "bottom right": "bottom_right",
                "center": "center",
                "centre": "center",
                "middle": "center",
            }
            preset = next((v for k, v in presets.items() if k in low), None)
            if preset:
                args = {"action": "move", "preset": preset}
        if args is not None:
            args["reason"] = text[:120]
            actions.append(
                {
                    "capability": "shell.hud",
                    "args": args,
                    "why": why_with_user_quote(request, "Explicit HUD control request."),
                }
            )
    if "shell.panel" in capabilities:
        # non-open panel verbs first — they never carry a content target
        panel_action = None
        if re.search(r"\bclose\b.*\bpanel\b", low) or re.search(r"\bpanel\b.*\bclose\b", low):
            panel_action = "close"
        elif re.search(r"\b(focus|bring)\b.*\bpanel\b", low):
            panel_action = "focus"
        elif re.search(r"\b(list|what|which)\b.*\bpanels?\b", low):
            panel_action = "list"
        if panel_action:
            actions.append(
                {
                    "capability": "shell.panel",
                    "args": {"action": panel_action},
                    "why": why_with_user_quote(request, f"Explicit panel {panel_action} request."),
                }
            )
            return actions[:2]
        nav = re.search(r"\bnavigate\b.*\bpanel\b.*?\bto\b\s+(.+)$", low) or re.search(
            r"\bopen\s+(.+?)\s+in\s+the\s+panel\b", low
        )
        if nav and not panel_req:
            target = nav.group(1).strip().strip("\"'.")[:200]
            target = re.sub(r"^(?:a|an|the)\s+", "", target).strip() or target
            if target:
                if re.match(r"^[\w.-]+\.[a-z]{2,}(/\S*)?$", target):
                    url = target if "://" in target else f"https://{target}"
                else:
                    from urllib.parse import quote_plus

                    url = f"https://www.google.com/search?q={quote_plus(target)}"
                actions.append(
                    {
                        "capability": "shell.panel",
                        "args": {"action": "navigate", "url": url},
                        "why": why_with_user_quote(request, "Explicit panel navigate request."),
                    }
                )
                return actions[:2]
        m = panel_req
        if m:
            target = m.group(1).strip().strip("\"'.")[:200]
            # articles are filler, not content: 'open a panel with the weather' -> 'weather'
            target = re.sub(r"^(?:a|an|the)\s+", "", target).strip() or target
            if target:
                if re.match(r"^[\w.-]+\.[a-z]{2,}(/\S*)?$", target):
                    url = target if "://" in target else f"https://{target}"
                else:
                    from urllib.parse import quote_plus

                    url = f"https://www.google.com/search?q={quote_plus(target)}"
                actions.append(
                    {
                        "capability": "shell.panel",
                        "args": {"action": "open", "url": url},
                        "why": why_with_user_quote(request, "Explicit panel open request."),
                    }
                )
    return actions[:2]


class DoerPlanner:
    def __init__(self, kernel_link: Any):
        self.link = kernel_link

    async def catalogue(self) -> dict[str, dict[str, Any]]:
        try:
            resp = await self.link.call("capability.list", {}, timeout=5.0)
        except Exception as e:
            log.warning("capability.list unavailable: %s", e)
            return {}
        return {c["id"]: c for c in resp.get("capabilities", []) if isinstance(c, dict) and "id" in c}

    async def complete(self, messages: list[dict[str, str]], *, conv: str, turn: str) -> str:
        resp = await self.link.call(
            "model.complete",
            {"role": "doer", "messages": messages, "conv": conv, "turn": turn, "max_tokens": 500, "temperature": 0},
            timeout=45.0,
        )
        return resp["content"]

    async def plan(self, request: str, *, conv: str, turn: str) -> dict[str, Any]:
        catalog = await self.catalogue()
        known = set(catalog)
        heuristic = deterministic_actions(request, known)
        if not known:
            return self._offline_plan(request)
        catalog_text = "\n".join(
            f"- {c['id']} ({c['risk']}): {c['summary']}" for c in sorted(catalog.values(), key=lambda x: x["id"])
        )
        messages = [
            {"role": "system", "content": CONTRACT + "\nCapability catalogue:\n" + catalog_text},
            {"role": "user", "content": request},
        ]
        model_error = "model planner produced no executable capability"
        last_error: str | None = None
        for attempt in range(2):
            if last_error is not None:
                messages = [
                    *messages,
                    {"role": "assistant", "content": "(invalid output)"},
                    {
                        "role": "user",
                        "content": f"Your output failed validation: {last_error}. Emit the corrected JSON object only.",
                    },
                ]
            try:
                raw = await self.complete(messages, conv=conv, turn=turn)
                output = _parse_output(raw)
                output["role"] = "doer"
                output["mood"] = normalize_mood(output.get("mood"))
                output.setdefault("actions", [])
                output.pop("handoff", None)
                for action in output["actions"]:
                    ensure_why_user_quote(action, request)
                validate("turn_output", output)
                unknown = [a["capability"] for a in output["actions"] if a.get("capability") not in known]
                if unknown:
                    raise ValueError(f"unknown capability in plan: {unknown[0]}")
                if output["actions"]:
                    output["_planner"] = "model"
                    return output
                break  # schema-valid "no action" is a planner answer, not malformed output
            except Exception as e:
                last_error = str(e)[:300]
                model_error = f"model planner invalid/unavailable: {type(e).__name__}"
                log.warning("doer model plan invalid (attempt %d): %s", attempt + 1, str(e)[:200])
        if heuristic:
            return self._heuristic_plan(request, heuristic, model_error)
        return {
            "schema_version": 1,
            "role": "doer",
            "say": "I do not have a capability that fits that request yet.",
            "mood": "neutral",
            "thought": "Doer planning produced no executable capability.",
            "actions": [],
            "uncertainty": [],
            "status_line": "no matching capability",
            "_planner": "none",
        }

    @staticmethod
    def _offline_plan(request: str) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "role": "doer",
            "say": "The kernel capability catalogue is unavailable, so I cannot safely act.",
            "mood": "neutral",
            "thought": "capability.list failed; no action attempted",
            "actions": [],
            "uncertainty": [
                {
                    "what": "The kernel capability catalogue was unavailable during planning.",
                    "kind": "other",
                    "owner": "mary",
                    "resolution_hint": "Check kernel health and the core/kernel link.",
                }
            ],
            "status_line": "capability catalogue unavailable",
            "_planner": "offline",
        }

    @staticmethod
    def _heuristic_plan(request: str, actions: list[dict[str, Any]], model_error: str) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "role": "doer",
            "say": "I found a matching safe capability and am sending it through approval and execution now.",
            "mood": "neutral",
            "thought": "Model planning did not yield an action; narrow deterministic P0.11 fallback matched.",
            "actions": actions,
            "uncertainty": [
                {
                    "what": f"The action plan used the degraded deterministic P0.11 parser because {model_error}.",
                    "kind": "other",
                    "owner": "mary",
                    "resolution_hint": "Improve work-tier Doer planning before adding broader capabilities.",
                }
            ],
            "status_line": "deterministic capability fallback",
            "_planner": "deterministic-fallback",
        }
