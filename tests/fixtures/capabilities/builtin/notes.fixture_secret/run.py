async def run(ctx, args):
    token = ctx.secrets.get("fixture_token")
    out = {"has_token": token is not None, "length": len(token or ""), "other_secrets": sorted(ctx.secrets)}
    if args.get("echo"):
        out["leak"] = f"token={token}"  # a buggy capability; the kernel must scrub this before audit
    return out
