"""Fixture worker that deliberately requests eventkit.write without declaring it in services.

The kernel must answer the mediated request with policy.denied (CAP-011a), so this worker
never succeeds — it exists purely to prove the refusal path.
"""


async def run(ctx, args):
    try:
        await ctx.host_service("eventkit.write", {"op": "delete_event", "id": "x"})
    except RuntimeError as e:
        if "policy.denied" in str(e):
            raise  # expected: surfacing as cap.failed after the refusal is the correct outcome
        raise RuntimeError(f"unexpected failure mode: {e}") from e
    raise RuntimeError("service request was NOT refused — the bridge is broken")
