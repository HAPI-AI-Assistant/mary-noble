import socket


async def run(ctx, args):
    try:
        socket.create_connection((args["host"], args["port"]), timeout=3).close()
        return {"connected": True}
    except OSError as e:
        return {"connected": False, "errno": e.errno, "error": type(e).__name__}
