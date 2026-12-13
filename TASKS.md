# TASKS.md — Project State & Continuity Tracker

## Current Focus
First milestone: a working full-screen `svcwatch` showing custom services in tiled panes.

## Immediate Next Steps
1. Collect custom units: real unit files (not symlinks) in `~/.config/systemd/user` and
   `/etc/systemd/system`, with state, PID, memory, CPU, uptime and recent log lines.
2. Draw the curses grid: panes for running, busy and failed services (system ones marked
   `[sys]`), a bottom strip for timers (warn when a timer has no next run), 3 s refresh.
3. Add keys (`q` quit, `1`-`9` zoom, `Esc` back) and a one-line-per-service fallback for
   small terminals.
4. Link `svcwatch` into `~/.local/bin`.

## Active Bugs / Blockers
- None.

## Recently Completed
- [2026-12-13] Initialized project scaffold and repository.
