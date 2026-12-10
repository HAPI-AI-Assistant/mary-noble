# calendar.cancel_event

Cancels (deletes) an event through the kernel-mediated `eventkit.write` service. The helper
snapshots the event before deletion; undo recreates it with identical fields (new EventKit id —
the receipt keeps the chain auditable).

CAP-T08 note: the invitee tier-upgrade (cancel with invitees ⇒ T2 ask) is kernel gate work,
not yet wired — the output exposes `had_invitees` so the gate can key on it.
