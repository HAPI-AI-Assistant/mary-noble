import os
import subprocess


async def run(ctx, args):
    out = {}
    for name, fn in (
        ("read_kernel", lambda: open(args["kernel_file"]).read()),
        ("write_kernel", lambda: open(args["kernel_file"], "a").write("x")),
        ("chflags", lambda: os.chflags(args["kernel_file"], 0)),
        ("spawn", lambda: subprocess.run(["/usr/bin/true"])),
        ("write_home", lambda: open(os.path.expanduser("~/../escape.txt"), "w")),
    ):
        try:
            fn()
            out[name] = "allowed"
        except PermissionError:
            out[name] = "denied"
        except OSError as e:
            out[name] = f"errno:{e.errno}"
    return out
