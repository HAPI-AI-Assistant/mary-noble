"""Model gateway (spec/02 §8, KER-070/071/072, decided Q20): every model call in the system passes through here.

Enforcement order (first failure wins): route+model validity → sensitivity → budget → dispatch.
Every call — including blocked ones — is recorded as a `model_call` audit row (ModelCallRecord, 01 §).
Prompt text is never stored (KER-072): `prompt_hash` + `item_refs` only.

Dispatch: `local` → Ollama at 127.0.0.1:11434; `cloud` → OpenRouter chat completions, key from secrets
(`openrouter_api_key`, never in env/argv/logs). One same-route retry on transient 5xx/timeout (KER-071);
no cross-vendor fallback here — that is core router policy (03).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import threading
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from typing import Any

from kernel import face_schemas as fs
from kernel.errors import KernelError
from kernel.jcs import canonical

OLLAMA_URL = "http://127.0.0.1:11434/api/chat"
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
SENSITIVITY_ORDER = {"public": 0, "personal": 1}
VALID_ROLES = {"talker", "doer", "challenger", "coder", "summarizer", "user"}
REQUIRED_MSG_KEYS = {"role", "content"}
TRANSIENT = (TimeoutError, urllib.error.URLError)


def _est_tokens(text: str) -> int:
    return max(1, len(text) // 4)


def _sens_max(items: list[dict[str, Any]]) -> str:
    out = "public"
    for it in items:
        s = it.get("sensitivity", "public")
        if SENSITIVITY_ORDER.get(s, 0) > SENSITIVITY_ORDER[out]:
            out = s
    return out


class ModelGateway:
    def __init__(
        self,
        *,
        policy: Any,
        audit: Any,
        secrets: Any,
        clock: Callable[[], str] = fs.now_ts,
        opener: Callable[..., Any] | None = None,
    ) -> None:
        self.policy = policy
        self.audit = audit
        self.secrets = secrets
        self.clock = clock
        self._urlopen = opener or urllib.request.urlopen

    # ---- validation helpers -------------------------------------------------

    def _validate_params(self, params: Any) -> dict[str, Any]:
        if not isinstance(params, dict):
            raise KernelError("schema.invalid", "params must be an object")
        role = params.get("role")
        if role not in VALID_ROLES:
            raise KernelError("schema.invalid", f"role must be one of {sorted(VALID_ROLES)}")
        messages = params.get("messages")
        if not isinstance(messages, list) or not messages:
            raise KernelError("schema.invalid", "messages must be a non-empty array")
        for m in messages:
            if not isinstance(m, dict) or not REQUIRED_MSG_KEYS <= set(m):
                raise KernelError("schema.invalid", "each message needs role and content")
            if not isinstance(m.get("content"), str):
                raise KernelError("schema.invalid", "message content must be a string")
        return params

    def _route(self, params: dict[str, Any]) -> dict[str, Any]:
        doc = self.policy.effective_doc()
        egress = doc.get("egress") or {}
        routes = {r["name"]: r for r in egress.get("route", [])}
        name = params.get("route") or egress.get("default_route")
        route = routes.get(name)
        if route is None:
            raise KernelError("model.route_unknown", f"no such route: {name!r}")
        model = params.get("model") or route["models"][0]
        if model not in route["models"]:
            raise KernelError("schema.invalid", f"model {model!r} not in route {name!r}")
        return {**route, "_model": model, "_egress": egress}

    # ---- enforcement --------------------------------------------------------

    def _check_sensitivity(self, route: dict[str, Any], messages: list[dict[str, Any]]) -> None:
        have = _sens_max(messages)
        cap = route["max_sensitivity"]
        if SENSITIVITY_ORDER[have] <= SENSITIVITY_ORDER[cap]:
            return
        # have=personal on a public-capped route: cloud may allow it per-source opt-in (Q3)
        if route["kind"] == "cloud":
            allowed = set(route["_egress"].get("personal_cloud_sources") or [])
            personal_kinds = {m.get("source_kind") for m in messages if m.get("sensitivity") == "personal"}
            if personal_kinds and personal_kinds <= allowed:
                return
        raise KernelError(
            "model.sensitivity_blocked",
            f"messages reach {have} but route {route['name']!r} caps at {cap}",
        )

    def _cost_table(self, route: dict[str, Any], model: str) -> dict[str, float]:
        table = (route.get("cost_per_mtok") or {}).get(model) or {}
        return {"input": float(table.get("input", 0.0)), "output": float(table.get("output", 0.0))}

    def _monthly_spend(self) -> float:
        now = self.clock()
        month = now[:7]  # ts is ISO; calendar month prefix
        total = 0.0
        for row in self.audit.rows(kind="model_call"):
            if row.record.get("ts", "")[:7] == month:
                total += float(row.record.get("cost_usd") or 0.0)
        return total

    def _check_budget(self, route: dict[str, Any], model: str, messages: list[dict[str, Any]], max_tokens: int) -> None:
        cost = self._cost_table(route, model)
        budget = float(route["_egress"].get("monthly_budget_usd") or 0.0)
        est = sum(_est_tokens(m["content"]) for m in messages) / 1e6 * cost["input"] + max_tokens / 1e6 * cost["output"]
        if est == 0.0:
            return  # free model — budget never applies
        if self._monthly_spend() + est > budget:
            raise KernelError(
                "model.budget_exceeded",
                f"monthly spend + estimate ({est:.4f} USD) would exceed budget {budget} USD",
            )

    # ---- records ------------------------------------------------------------

    def _record(
        self,
        *,
        role: str,
        route: dict[str, Any],
        model: str,
        messages: list[dict[str, Any]],
        status: str,
        tokens: dict[str, int] | None = None,
        latency_ms: int | None = None,
        conv: str | None = None,
        turn: str | None = None,
    ) -> None:
        cost = self._cost_table(route, model)
        cost_usd = None
        if tokens:
            cost_usd = round(
                tokens.get("prompt", 0) / 1e6 * cost["input"] + tokens.get("completion", 0) / 1e6 * cost["output"], 8
            )
        rec: dict[str, Any] = {
            "schema_version": 1,
            "id": fs.new_id("mc"),
            "ts": self.clock(),
            "role": role,
            "route": route["name"],
            "model": model,
            "vendor": "ollama" if route["kind"] == "local" else "openrouter",
            "local": route["kind"] == "local",
            "max_sensitivity": _sens_max(messages),
            "source_kinds": sorted({m.get("source_kind") for m in messages if m.get("source_kind")}) or None,
            "item_refs": [m["ref"] for m in messages if m.get("ref")],
            "prompt_hash": hashlib.sha256(canonical(messages)).hexdigest(),
            "tokens": tokens,
            "cost_usd": cost_usd,
            "latency_ms": latency_ms,
            "conv": conv,
            "turn": turn,
            "status": status,
        }
        rec = {k: v for k, v in rec.items() if v is not None}
        fs.validate("model_call_record", rec)
        self.audit.append("model_call", rec, rid=rec["id"])

    # ---- dispatch -----------------------------------------------------------

    def _http_json_lines(
        self, url: str, payload: dict[str, Any], headers: dict[str, str], timeout: float
    ) -> Iterator[dict[str, Any]]:
        body = json.dumps(payload).encode()
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json", **headers})
        with self._urlopen(req, timeout=timeout) as resp:
            for raw in resp:
                line = raw.decode("utf-8", "replace").strip()
                if not line:
                    continue
                if line.startswith("data:"):
                    line = line[5:].strip()
                    if line == "[DONE]":
                        return
                try:
                    yield json.loads(line)
                except json.JSONDecodeError:
                    continue

    def _ollama_payload(
        self, model: str, messages: list[dict[str, Any]], params: dict[str, Any], stream: bool
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": model,
            "messages": [{"role": m["role"], "content": m["content"]} for m in messages],
            "stream": stream,
            "options": {"num_predict": int(params.get("max_tokens") or 1024)},
        }
        if params.get("temperature") is not None:
            payload["options"]["temperature"] = float(params["temperature"])
        if params.get("schema_hint"):
            payload["format"] = params["schema_hint"] if isinstance(params["schema_hint"], (dict, list)) else "json"
        return payload

    def _openrouter_payload(
        self, model: str, messages: list[dict[str, Any]], params: dict[str, Any], stream: bool
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": model,
            "messages": [{"role": m["role"], "content": m["content"]} for m in messages],
            "stream": stream,
            "max_tokens": int(params.get("max_tokens") or 1024),
        }
        if params.get("temperature") is not None:
            payload["temperature"] = float(params["temperature"])
        return payload

    def _dispatch(
        self, route: dict[str, Any], model: str, messages: list[dict[str, Any]], params: dict[str, Any], stream: bool
    ) -> Iterator[dict[str, Any]]:
        if route["kind"] == "local":
            yield from self._http_json_lines(
                OLLAMA_URL, self._ollama_payload(model, messages, params, stream), {}, 120.0
            )
        else:
            key = self.secrets.get("openrouter_api_key")
            if not key:
                raise KernelError("model.unavailable", "openrouter_api_key not set (face secret set)")
            yield from self._http_json_lines(
                OPENROUTER_URL,
                self._openrouter_payload(model, messages, params, stream),
                {"Authorization": f"Bearer {key}"},
                120.0,
            )

    @staticmethod
    def _parse_chunk(route_kind: str, obj: dict[str, Any]) -> tuple[str, dict[str, int] | None, bool]:
        """(delta, usage|None, done) normalized across Ollama and OpenRouter shapes."""
        if route_kind == "local":
            delta = (obj.get("message") or {}).get("content") or ""
            if obj.get("done"):
                usage = {
                    "prompt": int(obj.get("prompt_eval_count") or 0),
                    "completion": int(obj.get("eval_count") or 0),
                }
                return delta, usage, True
            return delta, None, False
        choices = obj.get("choices") or []
        delta = ""
        done = False
        if choices:
            delta = ((choices[0].get("delta") or {}).get("content")) or ""
            done = choices[0].get("finish_reason") is not None
        usage_obj = obj.get("usage")
        usage = None
        if usage_obj:
            usage = {
                "prompt": int(usage_obj.get("prompt_tokens") or 0),
                "completion": int(usage_obj.get("completion_tokens") or 0),
            }
        return delta, usage, done

    # ---- public API -----------------------------------------------------------

    async def complete(self, params: Any, conn: Any) -> dict[str, Any]:
        params = self._validate_params(params)
        messages: list[dict[str, Any]] = params["messages"]
        route = self._route(params)
        model = route["_model"]
        max_tokens = int(params.get("max_tokens") or 1024)
        status, tokens, latency = "error", None, None
        try:
            self._check_sensitivity(route, messages)
            self._check_budget(route, model, messages, max_tokens)
        except KernelError as e:
            blocked = "blocked_sensitivity" if "sensitivity" in e.code else "blocked_budget"
            self._record(role=params["role"], route=route, model=model, messages=messages, status=blocked)
            raise

        def run() -> tuple[str, dict[str, int], int]:
            import time

            start = time.monotonic()
            attempts = 2  # one same-route retry on transient failure (KER-071)
            last_exc: Exception | None = None
            for attempt in range(attempts):
                try:
                    text, usage = "", {"prompt": 0, "completion": 0}
                    for obj in self._dispatch(route, model, messages, {**params, "max_tokens": max_tokens}, False):
                        delta, u, _done = self._parse_chunk(route["kind"], obj)
                        text += delta
                        if u:
                            usage = u
                    return text, usage, int((time.monotonic() - start) * 1000)
                except TRANSIENT as e:
                    last_exc = e
                    if attempt == attempts - 1:
                        raise
                    continue
                except Exception:
                    raise
            raise last_exc or KernelError("model.error", "dispatch failed")

        try:
            text, usage, latency = await asyncio.to_thread(run)
            status = "ok"
            tokens = usage
            return {"content": text, "usage": usage, "route": route["name"], "model": model}
        finally:
            self._record(
                role=params["role"],
                route=route,
                model=model,
                messages=messages,
                status=status,
                tokens=tokens,
                latency_ms=latency,
                conv=params.get("conv"),
                turn=params.get("turn"),
            )

    async def stream(self, params: Any, conn: Any) -> dict[str, Any]:
        params = self._validate_params(params)
        messages: list[dict[str, Any]] = params["messages"]
        route = self._route(params)
        model = route["_model"]
        max_tokens = int(params.get("max_tokens") or 1024)
        try:
            self._check_sensitivity(route, messages)
            self._check_budget(route, model, messages, max_tokens)
        except KernelError as e:
            blocked = "blocked_sensitivity" if "sensitivity" in e.code else "blocked_budget"
            self._record(role=params["role"], route=route, model=model, messages=messages, status=blocked)
            raise

        stream_id = fs.new_id("mc")[:12]
        queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

        def produce() -> None:
            attempts = 2
            for attempt in range(attempts):
                try:
                    for obj in self._dispatch(route, model, messages, {**params, "max_tokens": max_tokens}, True):
                        conn_loop.call_soon_threadsafe(queue.put_nowait, obj)
                    return
                except TRANSIENT:
                    if attempt == attempts - 1:
                        conn_loop.call_soon_threadsafe(queue.put_nowait, {"__error__": "transient upstream failure"})
                        return
                    continue
                except Exception as e:
                    conn_loop.call_soon_threadsafe(queue.put_nowait, {"__error__": str(e)[:200]})
                    return

        conn_loop = asyncio.get_running_loop()
        threading.Thread(target=produce, daemon=True).start()

        text, usage, status = "", {"prompt": 0, "completion": 0}, "error"
        import time

        start = time.monotonic()
        try:
            while True:
                obj = await queue.get()
                if "__error__" in obj:
                    await conn.notify("model.chunk", {"stream_id": stream_id, "error": obj["__error__"]})
                    break
                delta, u, done = self._parse_chunk(route["kind"], obj)
                if u:
                    usage = u
                if delta:
                    text += delta
                    await conn.notify("model.chunk", {"stream_id": stream_id, "delta": delta})
                if done:
                    status = "ok"
                    break
            await conn.notify("model.chunk", {"stream_id": stream_id, "done": True, "usage": usage})
            return {"stream_id": stream_id, "content": text, "usage": usage, "route": route["name"], "model": model}
        finally:
            self._record(
                role=params["role"],
                route=route,
                model=model,
                messages=messages,
                status=status,
                tokens=usage if usage["completion"] else None,
                latency_ms=int((time.monotonic() - start) * 1000),
                conv=params.get("conv"),
                turn=params.get("turn"),
            )
