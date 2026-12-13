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
The dashboard is not built yet. For now, this prints a one-off plain-text report:

```sh
python3 svcwatch.py
```

It lists each custom service and timer with its state, PID, memory, CPU time, uptime
or next run, and the last five journal lines of each service. Requires Python 3.10+.

"Custom" means real unit files (not symlinks) in `~/.config/systemd/user` (or under
`$XDG_CONFIG_HOME`) and `/etc/systemd/system`. Template units (`name@.service`) are
skipped. System logs are only shown if your account may read the system journal.

## Project docs
`AGENTS.md`, `TASKS.md`, `DECISIONS.md`, `HANDOFF.md`

## License
GPL-3.0-or-later, see `LICENSE`.
