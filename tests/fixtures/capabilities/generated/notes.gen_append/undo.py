async def undo(ctx, receipt_data):
    return {"deleted": receipt_data["note_id"]}
