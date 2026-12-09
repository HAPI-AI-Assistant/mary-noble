async def run(ctx, args):
    text = args["text"]
    if ctx.dry_run:
        ctx.dry_run_summary(f"would echo {len(text)} characters; no state changes")
    return {"echo": text}
