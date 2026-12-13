#!/usr/bin/env python3
# svcwatch - Copyright (C) 2026 DutchProcrastinator
# SPDX-License-Identifier: GPL-3.0-or-later
"""View-only status of custom systemd services and timers."""

import os
import re
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

TIMEOUT = 5
LOG_LINES = 5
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


def main():
    """Print a one-off plain-text report."""
    units = collect()
    now = time.time()
    if not units:
        print("No custom units found.")
    for unit in units:
        print(summary(unit, now))
        for line in unit.logs:
            print(f"    {line}")


if __name__ == "__main__":
    main()
