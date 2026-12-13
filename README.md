# svcwatch

A full-screen, view-only terminal dashboard for your custom systemd services.

## Planned features
- Tmux-style panes with status and recent logs for running, busy and failed services
- User and system (`[sys]`) services
- Bottom strip for timer jobs, with a warning for timers that have no next run
- Dark CLI look, refresh every 3 seconds, resizes with the terminal
- `q` quit, `1`-`9` zoom into a pane, `Esc` back

## Stack
Python 3 standard library (`curses`). Requires Linux with systemd.

## Usage
Not implemented yet. The plan is to run `python3 svcwatch.py`, or `svcwatch` once it is
linked into `~/.local/bin`.

## Project docs
`AGENTS.md`, `TASKS.md`, `DECISIONS.md`, `HANDOFF.md`

## License
GPL-3.0-or-later, see `LICENSE`.
