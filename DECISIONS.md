# DECISIONS.md — Architecture Decision Log

Format: `[YYYY-MM-DD] Decision — Reason`

- [2026-12-13] Full-screen terminal app instead of an HTML page — no port, web server or background service, and nothing exposed to other devices.
- [2026-12-13] Single Python file using `curses`, standard library only — nothing to install.
- [2026-12-13] View only, local machine, user and system custom services — keeps the tool simple and unable to change anything.
