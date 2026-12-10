"""Undo calendar.cancel_event: recreate the deleted event from the helper snapshot.

The recreation is a create with identical fields — EventKit necessarily assigns a new id;
the returned `new_id` plus the receipt's original `id` keep the chain auditable.
"""


async def undo(ctx, receipt_data):
    snap = receipt_data.get("snapshot") or {}
    if not snap.get("title") or not snap.get("start"):
        raise RuntimeError("receipt has no snapshot to restore")
    if ctx.dry_run:
        ctx.dry_run_summary(f"would recreate '{snap['title']}'; nothing written")
        return {"restored": False, "id": receipt_data["id"]}
    payload = {
        "op": "create_event",
        "calendar": snap.get("calendar", "Personal"),
        "title": snap["title"],
        "start": snap["start"],
        "end": snap["end"],
        "all_day": bool(snap.get("all_day", False)),
    }
    if snap.get("location"):
        payload["location"] = snap["location"]
    result = await ctx.host_service("eventkit.write", payload)
    if not result.get("created"):
        raise RuntimeError("helper did not confirm the recreation")
    return {"restored": True, "id": receipt_data["id"], "new_id": result.get("id")}
