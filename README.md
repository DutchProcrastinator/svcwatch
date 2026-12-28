# svcwatch

A full-screen, view-only terminal dashboard for your custom systemd services.

![svcwatch with example services](docs/screenshot.png)

## Features
- Panes with status and recent logs for failed, busy and running services, failed first
- User and system (`[sys]`) services; stopped ones are named on one line
- Bottom strip for timers, with a warning for timers that have no next run
- Dark look, refresh every 3 seconds, follows terminal resizes
- One line per unit when the terminal is too small for panes

## Stack
Python 3 standard library (`curses`). Requires Linux with systemd.

## Install
Requires Python 3.10+. From the cloned folder:

```sh
ln -s "$PWD/svcwatch.py" ~/.local/bin/svcwatch
```

## Usage
```sh
svcwatch          # full-screen dashboard
svcwatch --once   # plain-text report
```

Keys: `1`-`9` zoom into a pane, `Esc` back, `q` quit.

"Custom" means real unit files (not symlinks) in `~/.config/systemd/user` (or under
`$XDG_CONFIG_HOME`) and `/etc/systemd/system`. Template units (`name@.service`) are
skipped. System logs are only shown if your account may read the system journal.

## Tests
```sh
python3 -m unittest
```

## Project docs
`AGENTS.md`, `TASKS.md`, `DECISIONS.md`, `HANDOFF.md`

## License
GPL-3.0-or-later, see `LICENSE`.
