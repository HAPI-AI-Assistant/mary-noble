async def run(ctx, args):
    if ctx.dry_run:
        ctx.dry_run_summary("would create an event with invitees")
        return {"would_create": True}
    return {"created": True}
