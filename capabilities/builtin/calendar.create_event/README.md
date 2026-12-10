# calendar.create_event

Creates one event in a named calendar. The write itself is performed by the macOS face-helper
through EventKit; this worker only validates and mediates. Undo deletes the created event —
one `face undo <action_id>` and it is gone.

Honest limits: recurring events, invitees, and alarms are not supported yet; undo of an undo
is meaningless here because the recreated state is simply "event absent".
