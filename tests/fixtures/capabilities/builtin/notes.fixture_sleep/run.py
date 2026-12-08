import asyncio


async def run(ctx, args):
    await asyncio.sleep(30)
    return {"slept": True}
