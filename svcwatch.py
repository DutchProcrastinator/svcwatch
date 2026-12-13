#!/usr/bin/env python3
# svcwatch - Copyright (C) 2026 DutchProcrastinator
# SPDX-License-Identifier: GPL-3.0-or-later
"""View-only status of custom systemd services and timers."""

import argparse
import curses
import locale
import os
import re
import subprocess
import sys
import textwrap
import threading
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

TIMEOUT = 5
LOG_LINES = 30
REPORT_LINES = 5
ZOOM_LINES = 300
REFRESH = 3
MIN_PANE_WIDTH = 40
MIN_PANE_HEIGHT = 6
PANE_ORDER = {"failed": 0, "busy": 1, "running": 2, "unknown": 3}
# Journal prefix "Dec 13 00:47:47 name[123]: " is shortened to the time in panes.
LOG_PREFIX = re.compile(r"^\S+ [ \d]\d (\d\d:\d\d:\d\d) [^\[:]+(?:\[\d+\])?: ")
SUFFIXES = (".service", ".timer")
PROPERTIES = (
    "Id,Description,Type,LoadState,ActiveState,SubState,Result,MainPID,"
    "MemoryCurrent,CPUUsageNSec,ActiveEnterTimestamp,InactiveExitTimestamp,"
    "NextElapseUSecRealtime,NextElapseUSecMonotonic,LastTriggerUSec"
)
SPAN_UNITS = {
    "y": 31557600, "month": 2629800, "w": 604800, "d": 86400, "h": 3600,
    "min": 60, "s": 1, "ms": 1e-3, "us": 1e-6,
}
ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")


@dataclass
class Unit:
    name: str
    system: bool
    description: str = ""
    type: str = ""
    load: str = ""
    active: str = ""
    sub: str = ""
    result: str = ""
    pid: int | None = None
    memory: int | None = None       # bytes
    cpu: float | None = None        # seconds of CPU time
    since: float | None = None      # epoch seconds it has been up or starting
    next_run: float | None = None   # timers: epoch seconds
    last_run: float | None = None   # timers: epoch seconds
    logs: list[str] = field(default_factory=list)

    @property
    def is_timer(self):
        return self.name.endswith(".timer")

    @property
    def category(self):
        """One of: failed, busy, running, stopped, unknown."""
        if self.active == "failed" or self.load in ("error", "bad-setting"):
            return "failed"
        if self.active in ("activating", "deactivating", "reloading", "refreshing"):
            return "busy"
        return {"active": "running", "inactive": "stopped"}.get(self.active, "unknown")

    @property
    def no_next_run(self):
        """True for a timer that will not fire again as things stand."""
        # While its job runs (sub "running") the next run is not scheduled yet.
        return self.is_timer and self.next_run is None and self.sub != "running"


def unit_dirs():
    """Return (directory, is_system) pairs that hold custom units."""
    config = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return [(Path(config) / "systemd/user", False), (Path("/etc/systemd/system"), True)]


def discover(directory):
    """Names of real service and timer files; symlinks and templates are skipped."""
    try:
        entries = list(os.scandir(directory))
    except OSError:
        return []
    return sorted(
        e.name for e in entries
        if e.name.endswith(SUFFIXES)
        and not e.name.rsplit(".", 1)[0].endswith("@")
        and e.is_file(follow_symlinks=False)
    )


def run(args):
    """Run a command and return its stdout, or None if it failed."""
    try:
        done = subprocess.run(
            args, capture_output=True, text=True, errors="replace", timeout=TIMEOUT
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout if done.returncode == 0 else None


def parse_show(text):
    """Split `systemctl show` output into one property dict per unit."""
    blocks = []
    for chunk in text.strip().split("\n\n"):
        props = dict(line.split("=", 1) for line in chunk.splitlines() if "=" in line)
        if props:
            blocks.append(props)
    return blocks


def parse_number(value):
    """Integer property, or None for unset values."""
    if not value.isdigit() or int(value) >= 2**64 - 1:
        return None
    return int(value)


def parse_timestamp(value):
    """Epoch seconds from a `--timestamp=unix` value such as '@1700000000'."""
    number = parse_number(value.removeprefix("@"))
    return float(number) if number else None


def parse_span(value):
    """Seconds from a systemd time span such as '1d 2h 3.5s', or None."""
    total = 0.0
    for part in value.split():
        match = re.fullmatch(r"([\d.]+)([a-z]+)", part)
        if not match or match[2] not in SPAN_UNITS:
            return None
        total += float(match[1]) * SPAN_UNITS[match[2]]
    return total or None


def make_unit(name, system, props, boot):
    """Build a Unit from its properties; `boot` is the epoch time at monotonic zero."""
    get = props.get
    next_run = parse_timestamp(get("NextElapseUSecRealtime", ""))
    monotonic = parse_span(get("NextElapseUSecMonotonic", ""))
    if monotonic is not None:
        next_run = min(filter(None, (next_run, boot + monotonic)))
    unit = Unit(
        name=name,
        system=system,
        description=get("Description", ""),
        type=get("Type", ""),
        load=get("LoadState", ""),
        active=get("ActiveState", ""),
        sub=get("SubState", ""),
        result=get("Result", ""),
        pid=parse_number(get("MainPID", "")) or None,
        memory=parse_number(get("MemoryCurrent", "")),
        next_run=next_run,
        last_run=parse_timestamp(get("LastTriggerUSec", "")),
    )
    cpu = parse_number(get("CPUUsageNSec", ""))
    unit.cpu = None if cpu is None else cpu / 1e9
    # A starting or oneshot unit has not "entered active" yet.
    started = "ActiveEnterTimestamp" if unit.active == "active" else "InactiveExitTimestamp"
    if unit.category in ("running", "busy"):
        unit.since = parse_timestamp(get(started, ""))
    return unit


def read_logs(name, system, lines=LOG_LINES):
    """Most recent journal lines for a unit, safe to draw on a terminal."""
    args = ["journalctl", "--quiet", "--no-pager", "--no-hostname",
            f"--lines={lines}", f"--unit={name}"]
    if not system:
        args.insert(1, "--user")
    output = run(args) or ""
    return [
        "".join(c if c.isprintable() else " " for c in ANSI.sub("", line))
        for line in output.splitlines()
    ]


def collect():
    """Status of every custom unit, user units first."""
    boot = time.time() - time.clock_gettime(time.CLOCK_MONOTONIC)
    units = []
    for directory, system in unit_dirs():
        names = discover(directory)
        if not names:
            continue
        scope = [] if system else ["--user"]
        output = run(["systemctl", *scope, "--timestamp=unix", "show",
                      f"--property={PROPERTIES}", "--", *names])
        blocks = parse_show(output or "")
        if len(blocks) != len(names):
            blocks = [{}] * len(names)  # query failed: report them as unknown
        for name, props in zip(names, blocks):
            unit = make_unit(name, system, props, boot)
            if not unit.is_timer:
                unit.logs = read_logs(name, system)
            units.append(unit)
    return units


def format_duration(seconds):
    """Short form of a duration: '45s', '12m', '3h 05m', '2d 04h'."""
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m"
    if seconds < 86400:
        return f"{seconds // 3600}h {seconds % 3600 // 60:02d}m"
    return f"{seconds // 86400}d {seconds % 86400 // 3600:02d}h"


def summary(unit, now):
    """One line describing a unit."""
    parts = [
        f"{unit.name}{' [sys]' if unit.system else ''}",
        f"{unit.category} ({unit.active or '?'}/{unit.sub or '?'})",
    ]
    if unit.pid:
        parts.append(f"pid {unit.pid}")
    if unit.memory is not None:
        parts.append(f"mem {unit.memory / 2**20:.1f}M")
    if unit.cpu is not None:
        parts.append(f"cpu {unit.cpu:.1f}s")
    if unit.since:
        parts.append(f"up {format_duration(now - unit.since)}")
    if unit.no_next_run:
        parts.append("WARNING: no next run")
    elif unit.next_run:
        parts.append(f"next in {format_duration(unit.next_run - now)}")
    return "  ".join(parts)


# --- layout (no terminal needed) -------------------------------------------

def key_of(unit):
    return (unit.system, unit.name)


def label(unit):
    name = unit.name.removesuffix(".service")
    return f"{name} [sys]" if unit.system else name


def pane_units(units):
    """Services that get a pane, most urgent first."""
    shown = [u for u in units if not u.is_timer and u.category != "stopped"]
    return sorted(shown, key=lambda u: (PANE_ORDER[u.category], u.system, u.name))


def timer_units(units):
    """Timers, those with a warning first, then by next run."""
    return sorted(
        (u for u in units if u.is_timer),
        key=lambda u: (not u.no_next_run, u.next_run or 0, u.system, u.name),
    )


def grid(count, height, width):
    """Rectangles (y, x, h, w) for `count` panes, or None if they do not fit."""
    best, best_score = None, 0.0
    for cols in range(1, count + 1):
        rows = -(-count // cols)
        h, w = height // rows, width // cols
        if h < MIN_PANE_HEIGHT or w < MIN_PANE_WIDTH:
            continue
        score = min(w / 80, h / 14)
        if score > best_score:
            best, best_score = (cols, rows), score
    if best is None:
        return None
    cols, rows = best
    rects = []
    for i in range(count):
        row, col = divmod(i, cols)
        in_row = min(cols, count - row * cols)  # the last row may be wider
        x, right = width * col // in_row, width * (col + 1) // in_row
        y, bottom = height * row // rows, height * (row + 1) // rows
        rects.append((y, x, bottom - y, right - x))
    return rects


def clip(text, width):
    """Cut text to at most `width` terminal cells."""
    used = 0
    for i, char in enumerate(text):
        if unicodedata.combining(char):
            continue
        used += 2 if unicodedata.east_asian_width(char) in "WF" else 1
        if used > width:
            return text[:i]
    return text


def stats(unit, now):
    """Status line shown inside a pane."""
    parts = [f"{unit.active or '?'} ({unit.sub or '?'})"]
    if unit.category == "failed" and unit.result:
        parts.append(unit.result)
    if unit.since:
        parts.append(f"up {format_duration(now - unit.since)}")
    if unit.pid:
        parts.append(f"pid {unit.pid}")
    if unit.memory is not None:
        parts.append(f"mem {unit.memory / 2**20:.1f}M")
    if unit.cpu is not None:
        parts.append(f"cpu {format_cpu(unit.cpu)}")
    return "  ".join(parts)


def format_cpu(seconds):
    return f"{seconds:.1f}s" if seconds < 60 else format_duration(seconds)


def timer_line(unit, now):
    name = unit.name.removesuffix(".timer") + (" [sys]" if unit.system else "")
    if unit.no_next_run:
        when = "! no next run" + (" (stopped)" if unit.category == "stopped" else "")
    elif unit.next_run:
        when = f"next in {format_duration(unit.next_run - now)}"
    else:
        when = "job running"
    last = f"last {format_duration(now - unit.last_run)} ago" if unit.last_run else ""
    return f"{name:<34} {when:<24} {last}".rstrip()


# --- collection in the background ------------------------------------------

class Collector(threading.Thread):
    """Refreshes unit status so that keys stay responsive while commands run."""

    def __init__(self):
        super().__init__(daemon=True)
        self.units = None          # None until the first collection finishes
        self.updated = 0.0
        self.error = ""
        self.zoomed = None         # key_of() the unit that needs a long log
        self.wake = threading.Event()

    def run(self):
        while True:
            self.wake.clear()
            try:
                units = collect()
                for unit in units:
                    if key_of(unit) == self.zoomed:
                        unit.logs = read_logs(unit.name, unit.system, ZOOM_LINES)
                self.units, self.updated, self.error = units, time.time(), ""
            except Exception as exc:  # keep refreshing and show what went wrong
                self.error = f"{type(exc).__name__}: {exc}"
            self.wake.wait(REFRESH)


# --- drawing ----------------------------------------------------------------

STYLE = {}


def init_style():
    names = ("text", "dim", "running", "busy", "failed", "unknown", "stopped", "accent")
    STYLE.update(dict.fromkeys(names, curses.A_NORMAL))
    STYLE["dim"] = STYLE["stopped"] = curses.A_DIM
    if not curses.has_colors():
        return
    curses.start_color()
    colors = {
        "text": curses.COLOR_WHITE, "running": curses.COLOR_GREEN,
        "busy": curses.COLOR_YELLOW, "failed": curses.COLOR_RED,
        "unknown": curses.COLOR_MAGENTA, "accent": curses.COLOR_CYAN,
    }
    for number, (name, color) in enumerate(colors.items(), 1):
        curses.init_pair(number, color, curses.COLOR_BLACK)
        STYLE[name] = curses.color_pair(number)
    STYLE["dim"] = STYLE["stopped"] = STYLE["text"] | curses.A_DIM


def put(screen, y, x, text, width, style="text", extra=0):
    """Write text clipped to `width` cells and to the screen."""
    height, columns = screen.getmaxyx()
    if not (0 <= y < height and 0 <= x < columns):
        return
    text = clip(text, min(width, columns - x))
    try:
        screen.addstr(y, x, text, STYLE[style] | extra)
    except curses.error:  # raised after writing the bottom-right cell
        pass


def draw_box(screen, rect, title, style):
    y, x, h, w = rect
    put(screen, y, x, "┌" + "─" * (w - 2) + "┐", w, style)
    for row in range(y + 1, y + h - 1):
        put(screen, row, x, "│", 1, style)
        put(screen, row, x + w - 1, "│", 1, style)
    put(screen, y + h - 1, x, "└" + "─" * (w - 2) + "┘", w, style)
    put(screen, y, x + 2, f" {title} ", w - 4, style, curses.A_BOLD)


def draw_pane(screen, rect, unit, number, now):
    y, x, h, w = rect
    key = f"{number} " if number <= 9 else ""
    draw_box(screen, rect, f"{key}{label(unit)} · {unit.category}", unit.category)
    inner, left = w - 4, x + 2
    put(screen, y + 1, left, stats(unit, now), inner, unit.category)
    put(screen, y + 2, left, unit.description, inner, "dim")
    room = h - 4
    for i, line in enumerate(unit.logs[-room:] if room > 0 else []):
        put(screen, y + 3 + i, left, LOG_PREFIX.sub(r"\1 ", line), inner)


def draw_zoom(screen, rect, unit, now):
    y, x, h, w = rect
    draw_box(screen, rect, f"{label(unit)} · {unit.category}", unit.category)
    inner, left = w - 4, x + 2
    put(screen, y + 1, left, stats(unit, now), inner, unit.category)
    put(screen, y + 2, left, unit.description, inner, "dim")
    room = h - 5
    if room <= 0 or inner <= 0:
        return
    wrapped = [
        part for line in unit.logs
        for part in textwrap.wrap(line, inner, subsequent_indent="  ")
    ]
    for i, line in enumerate(wrapped[-room:] or ["No log lines."]):
        put(screen, y + 4 + i, left, line, inner)


def draw_timers(screen, top, height, width, timers, now):
    draw_box(screen, (top, 0, height, width), "timers", "accent")
    room = height - 2
    shown = timers if len(timers) <= room else timers[:room - 1]
    for i, unit in enumerate(shown):
        style = "busy" if unit.no_next_run else "text"
        put(screen, top + 1 + i, 2, timer_line(unit, now), width - 4, style)
    if len(shown) < len(timers):
        put(screen, top + height - 2, 2, f"+{len(timers) - len(shown)} more", width - 4, "dim")


def draw_list(screen, top, height, width, units, now):
    """One line per unit, for terminals too small for panes."""
    services = pane_units(units) + [
        u for u in units if not u.is_timer and u.category == "stopped"
    ]
    rows = []
    for number, unit in enumerate(services, 1):
        key = str(number) if number <= 9 and unit.category != "stopped" else " "
        rows.append((f"{key} {unit.category:<8}{label(unit)}  {stats(unit, now)}", unit.category))
    for unit in timer_units(units):
        style = "busy" if unit.no_next_run else "dim"
        rows.append((f"  {'timer':<8}{timer_line(unit, now)}", style))
    shown = rows if len(rows) <= height else rows[:max(height - 1, 0)]
    for i, (text, style) in enumerate(shown):
        put(screen, top + i, 0, text, width, style)
    if len(shown) < len(rows):
        put(screen, top + len(shown), 0, f"+{len(rows) - len(shown)} more", width, "dim")


def draw(screen, units, zoomed, updated, error, now):
    """Draw one frame."""
    screen.erase()
    height, width = screen.getmaxyx()
    if units is None:
        put(screen, 0, 0, error or "Collecting…", width, "failed" if error else "dim")
        screen.refresh()
        return

    services = [u for u in units if not u.is_timer]
    counts = {c: sum(u.category == c for u in services)
              for c in ("running", "busy", "failed", "stopped", "unknown")}
    head = "  ".join(f"{n} {c}" for c, n in counts.items() if n or c != "unknown")
    put(screen, 0, 0, "svcwatch", width, "accent", curses.A_BOLD)
    put(screen, 0, 10, head, width - 10)
    clock = time.strftime("%H:%M:%S", time.localtime(updated))
    note = f"refresh failed: {error}" if error else f"updated {clock}"
    if width > len(head) + 12 + len(note):
        put(screen, 0, width - len(note), note, len(note), "failed" if error else "dim")

    unit = next((u for u in units if key_of(u) == zoomed), None)
    hint = "Esc back  q quit" if unit else "1-9 zoom  q quit"
    put(screen, height - 1, 0, hint, width, "dim")
    body = height - 2
    if unit:
        draw_zoom(screen, (1, 0, body, width), unit, now)
        screen.refresh()
        return

    panes, timers = pane_units(units), timer_units(units)
    strip = min(len(timers) + 2, max(3, body // 3)) if timers else 0
    stopped = [label(u) for u in services if u.category == "stopped"]
    extra = 1 if stopped else 0
    rects = grid(len(panes), body - strip - extra, width) if panes else []
    if rects is None or width < MIN_PANE_WIDTH or body < MIN_PANE_HEIGHT:
        draw_list(screen, 1, body, width, units, now)
    else:
        if not panes:
            put(screen, 2, 2, "No running, busy or failed services." if services
                else "No custom services found.", width - 4, "dim")
        for number, (rect, pane) in enumerate(zip(rects, panes), 1):
            draw_pane(screen, (rect[0] + 1, *rect[1:]), pane, number, now)
        if stopped:
            put(screen, height - strip - 2, 0, "stopped: " + ", ".join(stopped), width, "stopped")
        if strip:
            draw_timers(screen, height - strip - 1, strip, width, timers, now)
    screen.refresh()


def dashboard(screen):
    """Event loop: redraw, react to keys, until q is pressed."""
    try:
        curses.curs_set(0)
    except curses.error:
        pass
    curses.set_escdelay(25)
    init_style()
    screen.bkgd(" ", STYLE["text"])
    screen.timeout(500)
    collector = Collector()
    collector.start()
    while True:
        units, zoomed = collector.units, collector.zoomed
        draw(screen, units, zoomed, collector.updated, collector.error, time.time())
        key = screen.getch()
        if key in (ord("q"), ord("Q")):
            return
        if key == 27:
            collector.zoomed = None
        elif ord("1") <= key <= ord("9") and units and not zoomed:
            panes = pane_units(units)
            if key - ord("1") < len(panes):
                collector.zoomed = key_of(panes[key - ord("1")])
                collector.wake.set()


def report():
    """Print a one-off plain-text report."""
    units = collect()
    now = time.time()
    if not units:
        print("No custom units found.")
    for unit in units:
        print(summary(unit, now))
        for line in unit.logs[-REPORT_LINES:]:
            print(f"    {line}")


def main():
    parser = argparse.ArgumentParser(
        prog="svcwatch", description="View-only dashboard for custom systemd services.")
    parser.add_argument("--once", action="store_true",
                        help="print a plain-text report and exit")
    args = parser.parse_args()
    if args.once or not (sys.stdin.isatty() and sys.stdout.isatty()):
        report()
        return
    locale.setlocale(locale.LC_ALL, "")
    try:
        curses.wrapper(dashboard)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
