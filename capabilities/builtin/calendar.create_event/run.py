"""calendar.create_event worker: validate, then EventKit write through the kernel service bridge.

The worker never touches EventKit itself (it physically cannot inside the sandbox) — the write is
mediated by the kernel to the helper act channel (CAP-011a). Undo is delete of the created event;
undo.py receives exactly the receipt data (CAP-020).
"""

from datetime import datetime


def _parse(ts):
    return datetime.fromisoformat(ts)


async def run(ctx, args):
    start, end = _parse(args["start"]), _parse(args["end"])
    if end <= start:
        raise ValueError("end must be after start")
    title, calendar = args["title"], args["calendar"]
    when = start.strftime("%Y-%m-%d %H:%M")
    if ctx.dry_run:
        ctx.dry_run_summary(f"would create '{title}' in {calendar} at {when}; nothing written")
        return {
            "created": False,
            "id": "",
            "calendar": calendar,
            "title": title,
            "start": args["start"],
            "end": args["end"],
            "all_day": bool(args.get("all_day", False)),
        }
    payload = {
        "op": "create_event",
        "calendar": calendar,
        "title": title,
        "start": args["start"],
        "end": args["end"],
        "all_day": bool(args.get("all_day", False)),
    }
    if args.get("notes"):
        payload["notes"] = args["notes"]
    if args.get("location"):
        payload["location"] = args["location"]
    result = await ctx.host_service("eventkit.write", payload)
    event_id = result.get("id", "")
    if not event_id:
        raise RuntimeError("helper returned no event id")
    ctx.receipt(
        {
            "id": event_id,
            "calendar": calendar,
            "title": title,
            "start": args["start"],
            "end": args["end"],
        },
        undo={"available": True},
    )
    return {
        "created": True,
        "id": event_id,
        "calendar": calendar,
        "title": title,
        "start": args["start"],
        "end": args["end"],
        "all_day": bool(args.get("all_day", False)),
    }
