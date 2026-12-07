async def run(ctx, args):
    if ctx.dry_run:
        ctx.dry_run_summary(f"would append {len(args['text'])} chars to {args['folder']}")
        return {"would_append": True}
    ctx.receipt({"note_id": "n-" + ctx.call_id[-6:]}, undo={"available": True, "description": "delete the note"})
    return {"appended": True, "folder": args["folder"]}
