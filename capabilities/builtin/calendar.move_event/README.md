# calendar.move_event

Moves an existing event to a new time. The helper snapshots the original times before moving,
and those become the undo receipt — undo puts the event back exactly where it was.
