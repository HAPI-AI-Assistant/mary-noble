"""Doer task lifecycle (spec/03 §3.3, spec/04 VOI-012/022/030).

P0.9 scope: the async task machinery — nudge exactly once, cancel mid-task, callback once.
Capability execution itself arrives in P0.11; until then the Doer produces a plan-shaped
honest status (no actions to execute) so the voice-loop timing behavior is real and testable.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field

log = logging.getLogger(__name__)

NUDGE_AFTER_S = 10.0  # VOI-012: task taking 10s ⇒ exactly one nudge


@dataclass
class DoerTask:
    id: str
    request: str
    conv: str
    turn: str
    state: str = "running"  # running | completed | failed | cancelled
    result_text: str | None = None
    nudged: bool = False
    _task: asyncio.Task | None = field(default=None, repr=False)
    _nudge_timer: asyncio.Task | None = field(default=None, repr=False)


class DoerRunner:
    """Owns DoerTask lifecycle; emits bus events through callbacks injected by core."""

    def __init__(self, emit):
        self.emit = emit  # async (topic, data, **meta) -> None
        self.tasks: dict[str, DoerTask] = {}

    def active_for_conv(self, conv: str) -> list[DoerTask]:
        return [t for t in self.tasks.values() if t.conv == conv and t.state == "running"]

    async def start(self, task: DoerTask, worker) -> None:
        self.tasks[task.id] = task
        await self.emit(
            "task.created",
            {"task_id": task.id, "request": task.request},
            conv=task.conv,
            turn=task.turn,
            trust="own_memory",
            sens="personal",
        )
        task._task = asyncio.create_task(self._run(task, worker), name=f"doer-{task.id}")
        task._nudge_timer = asyncio.create_task(self._nudge_after(task), name=f"nudge-{task.id}")

    async def _nudge_after(self, task: DoerTask) -> None:
        try:
            await asyncio.sleep(NUDGE_AFTER_S)
            if task.state == "running" and not task.nudged:
                task.nudged = True
                await self.emit(
                    "task.progress",
                    {"task_id": task.id, "status_line": "still working on it", "nudge": True},
                    conv=task.conv,
                    turn=task.turn,
                    trust="own_memory",
                    sens="personal",
                )
        except asyncio.CancelledError:
            pass

    async def _run(self, task: DoerTask, worker) -> None:
        try:
            task.result_text = await worker(task)
            if task.state == "cancelled":
                # VOI-T04: result computed after cancel is never spoken; the cancel row is the truth
                log.info("doer task %s finished after cancel — result discarded unspoken", task.id)
                return
            task.state = "completed"
            await self.emit(
                "task.completed",
                {"task_id": task.id, "result": task.result_text},
                conv=task.conv,
                turn=task.turn,
                trust="own_memory",
                sens="personal",
            )
        except asyncio.CancelledError:
            task.state = "cancelled"
        except Exception as e:
            task.state = "failed"
            await self.emit(
                "task.failed",
                {"task_id": task.id, "error": str(e)[:300]},
                conv=task.conv,
                turn=task.turn,
                trust="own_memory",
                sens="personal",
            )
        finally:
            if task._nudge_timer is not None:
                task._nudge_timer.cancel()

    async def cancel_conv_tasks(self, conv: str) -> list[str]:
        """VOI-T04: cancel mid-task — worker killed; either way a task.cancelled row is emitted."""
        cancelled = []
        for task in self.active_for_conv(conv):
            task.state = "cancelled"
            if task._task is not None:
                task._task.cancel()
            cancelled.append(task.id)
            await self.emit(
                "task.cancelled",
                {"task_id": task.id},
                conv=conv,
                turn=task.turn,
                trust="own_memory",
                sens="personal",
            )
        return cancelled
