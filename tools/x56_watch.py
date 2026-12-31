#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""x56_watch.py - record the X-56 throttle while you play, to catch ghost presses in a real game.

Linux only, Python 3.8+. Keep it next to x56_ghost.py. Read-only: nothing is ever written to the throttle.

  python3 x56_watch.py                      record until Ctrl+C, then list the suspicious presses
  python3 x56_watch.py --mark 29            use another button as the marker (default: 28, K1 up)
  python3 x56_watch.py --read FILE.csv      list the suspicious presses of a recording again

Saw a ghost press in game? Press the marker button right after it.
With the fix installed, this records what the game gets: the reports AFTER the fix.
If reading the throttle is refused, run the same command with sudo.
"""
import argparse
import os
import select
import sys
import time

import x56_ghost as g

SHORT = 0.05  # seconds: in my recordings, real presses last about 0.1 s or more


def clock(t):
    return time.strftime("%H:%M:%S", time.localtime(t))


def is_copy(reports, k, n):
    """The defect: does the byte of button n hold the position of the left lever, now or in the next report?"""
    value = reports[k][2][(n + 19) // 8]
    near = [reports[j][2][0] for j in (k, k + 1) if j < len(reports)]
    return any(abs((value - x + 128) % 256 - 128) <= 3 for x in near)


def presses(reports):
    """[(start, duration or None if still down, button, left lever, looks like a copy)] in order of start."""
    out, down, before = [], {}, None
    for k, (_, t, r) in enumerate(reports):
        now = g.pressed(r)
        if before is not None:
            for n in sorted(now - before):
                down[n] = len(out)
                out.append((t, None, n, g.levers(r)[0], is_copy(reports, k, n)))
            for n in before - now:
                if n in down:
                    start, _, _, lever, copy = out[down[n]]
                    out[down.pop(n)] = (start, t - start, n, lever, copy)
        before = now
    return out


def summary(reports, mark):
    if not reports:
        print("No report received: did anything move?")
        return
    found = presses(reports)
    short = [p for p in found if p[1] is not None and p[1] < SHORT and p[4]]
    quick = [p for p in found if p[1] is not None and p[1] < SHORT and not p[4]]
    marks = [p for p in found if p[2] == mark]
    print(f"\n{len(reports)} reports in {(reports[-1][1] - reports[0][1]) / 60:.0f} min, "
          f"{len(found)} presses, {len(marks)} marker(s)")
    print(f"\nPresses shorter than {SHORT * 1000:.0f} ms that match the left lever, probably ghosts: {len(short) or 'none'}")
    for t, d, n, lever, _ in short:
        print(f"  {clock(t)}  {g.name(n):22s} {d * 1000:4.0f} ms   left lever at {lever}")
    if quick:
        print(f"Other presses that short: {len(quick)}. They do not match the left lever: quick taps, most likely.")
    for t, *_ in marks:
        print(f"\nBefore the marker at {clock(t)}:")
        for start, d, n, lever, _ in [p for p in found if t - 30 <= p[0] < t][-5:]:
            print(f"  {clock(start)}  {g.name(n):22s} {'held' if d is None else f'{d * 1000:4.0f} ms'}   left lever at {lever}")
    print("\nA ghost can also last longer when nothing moves: trust your markers, not only this list.")


def record(fd, out, mark):
    """Records until Ctrl+C or until the throttle is unplugged. Every report is written at once."""
    reports, before = [], None
    try:
        while True:
            select.select([fd], [], [], 1)
            while True:
                try:
                    r = os.read(fd, 64)
                except BlockingIOError:
                    break
                except OSError:
                    r = b""
                if not r:
                    print("\nThe throttle was unplugged.")
                    return reports
                if len(r) != g.SIZE:
                    continue
                t = time.time()
                reports.append(("play", t, r))
                out.write(f"play;{t:.4f};{r.hex()}\n")
                now = g.pressed(r)
                new = now - before if before is not None else set()
                before = now
                if new:
                    print(f"{clock(t)}  {' + '.join(g.name(n) for n in sorted(new)):22s} left lever at {g.levers(r)[0]}"
                          + ("   <-- MARKER" if mark in new else ""))
    except KeyboardInterrupt:
        return reports


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
                                epilog="Button numbers: " + ", ".join(f"{n} {g.name(n)}" for n in g.TESTED))
    p.add_argument("--mark", type=int, choices=g.TESTED, default=28, metavar="N", help="marker button, by number")
    p.add_argument("--read", metavar="FILE", help="read a recording instead of the throttle")
    o = p.parse_args()
    if o.read:
        summary(g.load(o.read), o.mark)
        return
    fd, node, desc = g.open_throttle()
    state = {True: "loaded", False: "not loaded", None: "unknown"}[g.fix_loaded()]
    path = os.path.abspath(time.strftime("x56-watch-%Y%m%d-%H%M%S.csv"))
    with open(path, "w", buffering=1, encoding="utf-8") as out:
        out.write(f"# descriptor {desc.hex()}\n# fix {state}, marker {o.mark}\nphase;time;report\n")
        print(f"Recording {node} (fix: {state}). Leave this terminal open and play as usual.\n"
              f"After a ghost press: {g.name(o.mark)}. To stop: Ctrl+C.\n")
        reports = record(fd, out, o.mark)
    summary(reports, o.mark)
    print(f"\nRecording saved: {path}")


if __name__ == "__main__":
    main()
