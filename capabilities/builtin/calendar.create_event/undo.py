"""Undo calendar.create_event (CAP-020): delete the created event by its EventKit id.

Input is exactly the receipt data the create run stored. Recreation is impossible (the event
never existed before), so this undo is itself irreversible-vacuously: deleting what we created
restores the prior state exactly.
"""


async def undo(ctx, receipt_data):
    event_id = receipt_data["id"]
    if ctx.dry_run:
        ctx.dry_run_summary(f"would delete event {event_id}; nothing written")
        return {"deleted": False, "id": event_id}
    result = await ctx.host_service("eventkit.write", {"op": "delete_event", "id": event_id})
    if not result.get("deleted"):
        raise RuntimeError("helper did not confirm deletion")
    return {"deleted": True, "id": event_id}
