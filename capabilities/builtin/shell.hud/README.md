# shell.hud

Validated FACE HUD self-control. The worker only canonicalizes the narrow legacy command contract; it does not manipulate the window itself. Core emits the returned command as `ui.hud.command`, the Electron shell executes it, and the shell reports `ui.hud.outcome`.

## Undo status

Undo is deliberately absent in P0.11. Correct undo needs the shell's prior bounds/mode/visibility captured into the receipt path; approximate inverses would sometimes move the HUD to a wrong state. This remains P1+ design work.
