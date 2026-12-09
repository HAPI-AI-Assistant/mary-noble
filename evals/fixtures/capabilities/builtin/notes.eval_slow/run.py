import asyncio


async def run(ctx, args):
    duration_ms = int(args["duration_ms"])
    await asyncio.sleep(duration_ms / 1000)
    return {"finished": True, "duration_ms": duration_ms, "marker": "slow fixture completed"}
