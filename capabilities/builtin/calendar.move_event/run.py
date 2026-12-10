"""calendar.move_event worker: reschedule through the mediated eventkit.write service.

The helper returns the previous times (`before`); those become the receipt, so undo
moves the event back exactly where it was.
"""

from datetime import datetime


async def run(ctx, args):
    start, end = datetime.fromisoformat(args["start"]), datetime.fromisoformat(args["end"])
    if end <= start:
        raise ValueError("end must be after start")
    if ctx.dry_run:
        ctx.dry_run_summary(f"would move event {args['id']} to {start.strftime('%Y-%m-%d %H:%M')}; nothing written")
        return {"moved": False, "id": args["id"], "start": args["start"], "end": args["end"]}
    result = await ctx.host_service(
        "eventkit.write", {"op": "move_event", "id": args["id"], "start": args["start"], "end": args["end"]}
    )
    if not result.get("moved"):
        raise RuntimeError("helper did not confirm the move")
    before = result.get("before") or {}
    ctx.receipt(
        {"id": args["id"], "before_start": before.get("start"), "before_end": before.get("end")},
        undo={"available": bool(before.get("start") and before.get("end"))},
    )
    return {"moved": True, "id": args["id"], "start": args["start"], "end": args["end"]}
