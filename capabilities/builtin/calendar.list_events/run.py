"""calendar.list_events worker: range query through the mediated eventkit.read service.

T0 read-only; reversible-vacuously. Undo is meaningless for a read, so no undo.py —
the manifest still says reversible because nothing ever changes.
"""

MAX_EVENTS = 200


async def run(ctx, args):
    if ctx.dry_run:
        ctx.dry_run_summary("would list events in the given range; nothing is written either way")
    result = await ctx.host_service("eventkit.read", {"kind": "events", "start": args["start"], "end": args["end"]})
    events = result.get("events", [])[:MAX_EVENTS]
    return {"events": events}
