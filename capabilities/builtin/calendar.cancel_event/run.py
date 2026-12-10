"""calendar.cancel_event worker: delete through the mediated eventkit.write service.

The helper answers with the full event snapshot before deletion; that snapshot is the receipt,
so undo recreates the event with identical fields. EventKit assigns a NEW id on recreation —
the receipt records both so later audit can follow the chain (spec/07 §cancel).
"""


async def run(ctx, args):
    if ctx.dry_run:
        ctx.dry_run_summary(f"would cancel event {args['id']}; nothing written")
        return {"cancelled": False, "id": args["id"]}
    result = await ctx.host_service("eventkit.write", {"op": "delete_event", "id": args["id"]})
    if not result.get("deleted"):
        raise RuntimeError("helper did not confirm the cancellation")
    snap = result.get("snapshot") or {}
    ctx.receipt(
        {"id": args["id"], "snapshot": snap},
        undo={"available": bool(snap.get("title") and snap.get("start"))},
    )
    return {
        "cancelled": True,
        "id": args["id"],
        "title": snap.get("title"),
        "had_invitees": bool(snap.get("has_invitees")),
    }
