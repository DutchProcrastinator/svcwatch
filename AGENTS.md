# AGENTS.md — svcwatch

Full-screen terminal dashboard showing `systemctl status` for custom systemd services.
Stack: Python 3, standard library only (`curses`, `subprocess`). Linux with systemd.

## Cold start
Read `HANDOFF.md` (if present), `TASKS.md` and `DECISIONS.md` before exploring or editing.

## State sync
- Verify before recording anything as done.
- Keep `TASKS.md`, `DECISIONS.md`, `README.md` and `HANDOFF.md` current.
- Keep this file strictly under 60 lines.

## Coding standards
- Standard library only; no third-party packages.
- View only: never start, stop, restart, enable or edit a unit.
- Call `systemctl`/`journalctl` with argument lists and timeouts, never `shell=True`.
- Keep data collection separate from drawing so it can be tested without a terminal.
- Handle small terminals and resizes without crashing.

## Verification
- `python3 -m py_compile svcwatch.py` (once `svcwatch.py` exists).
- Run it in a real terminal and compare the states with `systemctl status`.

## Git
Make small atomic commits after verified changes, then `git push` to `origin`
without asking, when a remote is configured.
