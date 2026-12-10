"""Undo calendar.move_event: move the event back to the times the helper snapshoted before the move."""


async def undo(ctx, receipt_data):
    before_start, before_end = receipt_data.get("before_start"), receipt_data.get("before_end")
    if not before_start or not before_end:
        raise RuntimeError("receipt has no original times to restore")
    if ctx.dry_run:
        ctx.dry_run_summary(f"would move event {receipt_data['id']} back; nothing written")
        return {"restored": False, "id": receipt_data["id"]}
    result = await ctx.host_service(
        "eventkit.write",
        {"op": "move_event", "id": receipt_data["id"], "start": before_start, "end": before_end},
    )
    if not result.get("moved"):
        raise RuntimeError("helper did not confirm the restore")
    return {"restored": True, "id": receipt_data["id"]}
