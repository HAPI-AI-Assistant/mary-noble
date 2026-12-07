import sys


async def run(ctx, args):
    sys.stdout.write("x" * (3 << 20))
    sys.stdout.flush()
    return {"done": True}
