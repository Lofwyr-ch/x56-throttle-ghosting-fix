#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""x56_ghost.py - check a Saitek/Logitech X-56 throttle for ghost presses, and test the fix.

Linux only, Python 3.8+, no dependency. Read-only: nothing is ever written to the throttle.

  python3 x56_ghost.py info                      USB port, neighbours, power management
  python3 x56_ghost.py capture --name before     record raw reports WITHOUT the fix, then analyze them
  python3 x56_ghost.py verify  --name after      guided test WITH the fix installed
  python3 x56_ghost.py analyze x56-capture-before.csv

If reading the throttle is refused, run the same command with sudo.
"""
import argparse
import glob
import os
import select
import shutil
import subprocess
import sys
import time

SIZE = 13  # bytes per report
PROGRAM = "x56_fix_event"
CHECK = f"sudo bpftool prog show name {PROGRAM}"

BUTTONS = ["E (thumb)", "F push (upper wheel)", "G push (lower wheel)", "I (middle finger)", "H (index finger)",
           "SW1", "SW2", "SW3", "SW4", "SW5", "SW6",
           "TGL1 up", "TGL1 down", "TGL2 up", "TGL2 down", "TGL3 up", "TGL3 down", "TGL4 up", "TGL4 down",
           "H3 up", "H3 right", "H3 down", "H3 left", "H4 up", "H4 right", "H4 down", "H4 left",
           "K1 up", "K1 down", "SC wheel forward", "SC wheel back", "C push (mini-stick)",
           "SLD slider", "Mode M1", "Mode M2", "Mode S1"]
SC_WHEEL = {30, 31}  # its contacts can rest between two notches: never judged
TESTED = [n for n in range(1, 33) if n not in SC_WHEEL]


def name(n):
    return BUTTONS[n - 1]


# --- Decoding -----------------------------------------------------------------
# byte 0 + byte 1 bits 0-1: left lever; byte 1 bits 2-7 + byte 2 bits 0-3: right lever;
# byte 2 bits 4-7: buttons 1-4; bytes 3-6: buttons 5-36; bytes 7-12: 8-bit axes.

def levers(r):
    """Raw position (0-1023) of the left and right levers."""
    v = int.from_bytes(r[:3], "little")
    return v & 0x3FF, v >> 10 & 0x3FF


def pressed(r, ignore=frozenset()):
    """Tested buttons that are down in a report."""
    v = int.from_bytes(r[:7], "little") >> 20
    return {n for n in TESTED if v >> (n - 1) & 1} - ignore


def button_mask(byte, buttons):
    """Bits of a report byte that belong to these buttons."""
    return sum(1 << ((n + 19) % 8) for n in buttons if (n + 19) // 8 == byte)


def signed(x):
    return (x + 128) % 256 - 128


# --- Analysis -----------------------------------------------------------------

def glitches(reports, ignore=frozenset()):
    """reports: [(phase, time, 13 bytes)]. Returns [(index, byte, is_copy, chance)].

    A glitch is a byte that leaves its value for one report, then comes back. It is a copy when
    its value lies between byte 0 of this report and byte 0 of the next one (within 1): that is
    the signature of the defect. `chance` is the probability of such a match by luck alone.
    """
    out = []
    for i in range(1, len(reports) - 1):
        if not reports[i - 1][0] == reports[i][0] == reports[i + 1][0]:
            continue
        p, r, n = (reports[k][2] for k in (i - 1, i, i + 1))
        d = signed(n[0] - r[0])
        (xp, yp), (xr, yr), (xn, yn) = levers(p), levers(r), levers(n)
        for b in range(1, SIZE):
            if r[b] == p[b]:
                continue
            if b == 1:    # high bits of the left lever, low bits of the right one
                bad = (abs(xr - (xp + xn) / 2) > 150 and abs(xp - xn) < 200
                       or abs(yr - (yp + yn) / 2) > 24 and abs(yp - yn) < 16)
            elif b < 7:   # buttons; byte 2 also holds the high bits of the right lever
                keep = 0xFF ^ button_mask(b, ignore | SC_WHEEL)
                if b == 2:
                    keep &= 0xF0
                bad = (r[b] ^ p[b]) & keep and (r[b] ^ n[b]) & keep and not (p[b] ^ n[b]) & keep
                if b == 2:
                    bad = bad or abs(yr - (yp + yn) / 2) > 60 and abs(yp - yn) < 60
            else:         # 8-bit axes
                e = min(abs(r[b] - p[b]), abs(r[b] - n[b]))
                bad = e >= 6 and abs(p[b] - n[b]) < e and not min(p[b], n[b]) <= r[b] <= max(p[b], n[b])
            if bad:
                copy = min(0, d) - 1 <= signed(r[b] - r[0]) <= max(0, d) + 1
                out.append((i, b, copy, min(1.0, (abs(d) + 3) / 256)))
    return out


def lever_jumps(reports):
    """Reports where a lever leaves its path and comes back: [(index, lever, before, during, after)]."""
    out = []
    for i in range(1, len(reports) - 1):
        a, b, c = reports[i - 1], reports[i], reports[i + 1]
        if not a[0] == b[0] == c[0] or c[1] - a[1] > 0.05:
            continue
        for k, lever in enumerate(("left", "right")):
            p, r, n = (levers(x[2])[k] for x in (a, b, c))
            if abs(r - (p + n) / 2) > 40 and not min(p, n) - 20 <= r <= max(p, n) + 20:
                out.append((i, lever, p, r, n))
    return out


def analyze(reports, ignore=frozenset()):
    found = glitches(reports, ignore)
    copies = [g for g in found if g[2]]
    luck = sum(g[3] for g in found)
    print(f"\n{len(reports)} reports")
    if len(reports) < 1000:
        print("That is not much: move the levers without stopping, or use --factor 2.")
    print(f"\n{'Phase':28s} {'Reports':>8s} {'Left lever':>12s} {'Corrupted':>10s}")
    for ph in dict.fromkeys(p for p, _, _ in reports):
        x = [levers(r)[0] for p, _, r in reports if p == ph]
        n = sum(reports[g[0]][0] == ph for g in copies)
        print(f"{ph:28s} {len(x):8d} {f'{min(x)}-{max(x)}':>12s} {n:10d}")
    ghosts = sum(any(g[0] == i and 2 <= g[1] <= 6 for g in copies) for i in {g[0] for g in copies})
    print(f"\nOne-report glitches                 : {len(found)}")
    print(f"... that are copies of the left lever: {len(copies)}   ({luck:.1f} expected by luck)")
    print(f"... on button bytes (ghost presses)  : {ghosts}")
    if len(copies) >= 5 and len(copies) > 5 * luck:
        print(f"\n=> This throttle HAS the defect: {100 * len(copies) / len(reports):.2f} % of the reports are corrupted.")
    elif len(copies) >= 5 and len(copies) > 2 * luck:
        print("\n=> Unclear. Please open an issue on GitHub and attach the CSV file.")
    elif sum(2 <= g[1] <= 6 for g in found) >= 3:
        print("\n=> The defect was not seen, but some buttons flicker by themselves (worn contact?). See --ignore.")
    else:
        print("\n=> The defect was not seen. If the fix was not loaded, this throttle looks healthy.")
    return found


def load(path):
    out = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            part = line.strip().split(";")
            if len(part) == 3 and not line.startswith("#"):
                try:
                    r = bytes.fromhex(part[2])
                    t = float(part[1])
                except ValueError:
                    continue  # header line
                if len(r) == SIZE:
                    out.append((part[0], t, r))
    if not out:
        sys.exit(f"No report found in {path}.")
    return out


def save(path, desc, reports):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(f"# descriptor {desc.hex()}\nphase;time;report\n")
        fh.writelines(f"{p};{t:.4f};{r.hex()}\n" for p, t, r in reports)
    print(f"\nData saved: {os.path.abspath(path)}")


# --- Device -------------------------------------------------------------------

def read_file(path, default=""):
    try:
        with open(path) as fh:
            return fh.read().strip()
    except OSError:
        return default


def find_throttle():
    """(hidraw node, report descriptor, sysfs folder) of the joystick interface."""
    for d in sorted(glob.glob("/sys/class/hidraw/hidraw*")):
        if "0738:0000A221" not in read_file(d + "/device/uevent").upper():
            continue
        try:
            with open(d + "/device/report_descriptor", "rb") as fh:
                desc = fh.read()
        except OSError:
            continue
        if desc[:4] == b"\x05\x01\x09\x04":
            return "/dev/" + os.path.basename(d), desc, d
    sys.exit("X-56 throttle (0738:a221) not found. Check that it shows up in: lsusb -d 0738:")


def open_throttle():
    path, desc, _ = find_throttle()
    try:
        return os.open(path, os.O_RDONLY | os.O_NONBLOCK), path, desc
    except PermissionError:
        sys.exit(f"Reading {path} was refused. Run the same command with sudo.")


def fix_loaded():
    """True, False, or None when it cannot be known (needs root and bpftool)."""
    if os.geteuid() != 0 or not shutil.which("bpftool"):
        return None
    out = subprocess.run(["bpftool", "prog", "show", "name", PROGRAM], capture_output=True, text=True)
    return PROGRAM in out.stdout


def check_fix(wanted):
    state = fix_loaded()
    if state is wanted:
        return
    if state is None:
        print(f"Before you start, check that the fix is {'LOADED' if wanted else 'NOT loaded'}:\n\n    {CHECK}\n\n"
              + ("It must print one program." if wanted else "It must print nothing. Otherwise the capture shows "
                 "repaired reports, and the throttle looks healthy."))
        return
    if wanted:
        sys.exit("The fix is not loaded. Install it and plug the throttle in again (see README.md).")
    sys.exit("The fix is loaded, so the capture would show repaired reports. Unload it first (see README.md).")


class Reader:
    """Reads the throttle all the time, even while waiting for the keyboard: the kernel queue is small."""

    def __init__(self, fd):
        self.fd, self.reports, self.last = fd, [], None
        self.first = True

    def read(self, phase, delay):
        """Returns (new reports, typed line or None)."""
        ready = select.select([self.fd, sys.stdin], [], [], delay)[0]
        new, line = [], None
        while self.fd in ready:
            try:
                r = os.read(self.fd, 64)
            except BlockingIOError:
                break
            except OSError:
                r = b""
            if not r:
                sys.exit("\nThe throttle was unplugged during the test.")
            if len(r) != SIZE:
                sys.exit(f"\nUnexpected report size ({len(r)} bytes). Please open an issue on GitHub.")
            self.last = r
            if self.first:  # may date from before the device was opened
                self.first = False
                continue
            self.reports.append((phase, time.time(), r))
            new.append(r)
        if sys.stdin in ready:
            typed = os.read(sys.stdin.fileno(), 256)
            if not typed:
                raise EOFError
            line = typed.decode(errors="replace").strip().lower()
        return new, line

    def enter(self, text):
        print(text, end="", flush=True)
        while self.read("waiting", 0.5)[1] is None:
            pass

    def during(self, phase, seconds):
        end, seen = time.monotonic() + seconds, []
        while (left := end - time.monotonic()) > 0:
            seen += self.read(phase, min(left, 0.25))[0]
        return seen


# --- Commands -----------------------------------------------------------------

CAPTURE = [
    ("left lever at one stop", 60, "Put the LEFT lever at one stop and leave it there."),
    ("left lever halfway", 60, "Put the LEFT lever halfway and leave it there."),
    ("left lever at other stop", 60, "Put the LEFT lever at the other stop and leave it there."),
    ("levers moving", 60, "Move the levers from stop to stop, slowly then fast: 30 s left only, 30 s both."),
]


def cmd_capture(o):
    check_fix(False)
    fd, path, desc = open_throttle()
    rd = Reader(fd)
    print(f"\nReading {path}. Do NOT press any button during the whole capture (about 4 minutes).\n"
          "Unlock the two levers from each other.\n"
          "In steps 1 to 3, keep moving the RIGHT lever, the wheels and the mini-stick: "
          "a throttle at rest sends nothing.")
    for k, (ph, sec, what) in enumerate(CAPTURE, 1):
        sec *= o.factor
        rd.enter(f"\n[{k}/{len(CAPTURE)}] {what} ({sec:.0f} s)\n      Press Enter to start...")
        time.sleep(0.5)
        print(f"      {len(rd.during(ph, sec))} reports")
    reports = [x for x in rd.reports if x[0] != "waiting"]
    save(f"x56-capture-{o.name}.csv", desc, reports)
    if not reports:
        sys.exit("No report received: did anything move?")
    analyze(reports, o.ignore)


def without_presses(reports):
    """Drops the steps of `verify` where real presses are expected."""
    return [x for x in reports if x[0] != "waiting" and not x[0].startswith("presses")]


def cmd_analyze(o):
    reports = load(o.file)
    kept = without_presses(reports)
    if len(kept) < len(reports):
        print(f"{len(reports) - len(kept)} reports skipped: steps with real button presses.")
    if not kept:
        sys.exit("Nothing left to analyze.")
    analyze(kept, o.ignore)


SLOW = 5.0  # seconds: a press seen this late probably took several attempts


def press_series(rd, phase, ignore):
    res = dict(good=0, lost=[], stuck=[], late=[], skipped=[], others=[])
    todo = [n for n in TESTED if n not in ignore]
    for k, n in enumerate(todo, 1):
        print(f"  [{k:2d}/{len(todo)}] {name(n):24s} ", end="", flush=True)
        start = time.monotonic()
        while True:
            new, line = rd.read(phase, 0.25)
            seen = set().union(*(pressed(r, ignore) for r in new)) if new else set()
            res["others"] += [(n, m) for m in sorted(seen - {n})]
            if n in seen:
                late = time.monotonic() - start > SLOW and k > 1
                t = time.monotonic()
                while n in pressed(rd.last) and time.monotonic() - t < 1.5:
                    rd.read(phase, 0.05)
                if n in pressed(rd.last):
                    res["stuck"].append(n)
                    print("seen, but STUCK")
                else:
                    res["good"] += 1
                    if late:
                        res["late"].append(n)
                    print("ok, but late" if late else "ok")
                break
            if line is not None:
                res["skipped" if line.startswith("s") else "lost"].append(n)
                print("       -> " + ("skipped" if line.startswith("s") else "LOST"))
                break
    return res


def cmd_verify(o):
    check_fix(True)
    fd, path, desc = open_throttle()
    rd, f = Reader(fd), o.factor
    print(f"\nReading {path}. Close your games first. The test takes 4 to 7 minutes.")

    rd.enter("\n[1/5] Motion (60 s). Do NOT press any button. Move the levers from stop to stop, slowly then fast,\n"
             "      left alone then both together, and sometimes the wheels and the mini-stick.\n"
             "      Press Enter to start...")
    motion = rd.during("motion", 60 * f)
    print(f"      {len(motion)} reports")

    rd.enter("\n[2/5] Rest (30 s). Hands off. Press Enter to start...")
    time.sleep(0.5)
    rest = rd.during("rest", 30 * f)
    print(f"      {len(rest)} reports")

    series = {}
    for num, (stop, ok) in enumerate(((1023, lambda x: x > 1000), (0, lambda x: x < 24)), 3):
        print(f"\n[{num}/5] Real presses, both levers at the {stop} stop. Do not move any axis.\n"
              "      Press the button shown ONCE, briefly. The next one shows up by itself.\n"
              "      You pressed it once and nothing happened: hit Enter, do not press again. To skip: s then Enter.")
        while True:
            rd.enter("      Press Enter when you are ready...")
            if rd.last and ok(levers(rd.last)[0]):
                break
            pos = levers(rd.last)[0] if rd.last else "unknown"
            print(f"      The left lever reads {pos}: wrong stop. Push both levers to the other one.")
        series[stop] = press_series(rd, f"presses at {stop}", o.ignore)

    rd.enter("\n[5/5] Held button (20 s). Hold ONE button down, any of them, then press Enter.\n"
             "      Move the LEFT lever fast without letting go of the button...")
    held = rd.during("held button", 20 * f)
    print("      Done, you can let go.")
    save(f"x56-verify-{o.name}.csv", desc, rd.reports)
    return report(rd.reports, motion, rest, series, held, o.ignore)


def report(reports, motion, rest, series, held, ignore):
    """Prints the verdict. Returns the list of (state, title)."""
    out = []

    def line(state, title, detail):
        out.append((state, title))
        print(f"  {state:6s} {title:30s} {detail}")

    def who(rs):
        seen = sorted(set().union(*(pressed(r, ignore) for r in rs)))
        return (": " + ", ".join(name(n) for n in seen)) if seen else ""

    print("\n===== RESULT =====")
    bad = [r for r in motion if pressed(r, ignore)]
    if len(motion) < 1000:
        line("REDO", "Ghosts in motion", f"only {len(motion)} reports: keep moving the levers")
    else:
        line("FAIL" if bad else "OK", "Ghosts in motion", f"{len(bad)} of {len(motion)} reports{who(bad)}")
    moving = [x for x in reports if x[0] in ("motion", "held button")]
    copies = [g for g in glitches(moving, ignore) if g[2]]
    line("FAIL" if len(copies) > 0.001 * max(1, len(moving)) else "CHECK" if copies else "OK", "Corrupted bytes in motion",
         f"{len(copies)} (without the fix: about 0.5 to 2 %, so {len(moving) // 200} to {len(moving) // 50})")
    jumps = lever_jumps(moving)
    line("CHECK" if jumps else "OK", "Lever jumps", f"{len(jumps)}"
         + "".join(f"\n{'':10s}{lever} lever {a} -> {b} -> {c}" for _, lever, a, b, c in jumps[:5]))
    bad = [r for r in rest if pressed(r, ignore)]
    line("FAIL" if bad else "OK", "Ghosts at rest", f"{len(bad)} of {len(rest)} reports{who(bad)}")
    for stop, s in series.items():
        total = s["good"] + len(s["lost"]) + len(s["stuck"])
        state = "FAIL" if s["lost"] or s["stuck"] else "CHECK" if s["late"] or not total else "OK"
        line(state, f"Real presses at {stop}", f"{s['good']} of {total}")
        for key, text in (("lost", "lost"), ("stuck", "stuck"), ("skipped", "skipped"),
                          ("late", "seen late (if you had to press twice, the first press was lost)")):
            if s[key]:
                print(f"{'':10s}{text}: " + ", ".join(name(n) for n in s[key]))
        if s["others"]:
            print(f"{'':10s}seen instead of another one (ghost, or finger slip): "
                  + ", ".join(f"{name(m)} during {name(n)}" for n, m in dict.fromkeys(s["others"])))
    count = {n: sum(n in pressed(r) for r in held) for n in TESTED if n not in ignore}
    n = max(count, key=count.get)
    if not count[n] or len(held) < 200:
        line("REDO", "Held button", f"no button held, or lever hardly moved ({len(held)} reports)")
    else:
        gaps = sum(n in pressed(a) and n not in pressed(b) for a, b in zip(held, held[1:]))
        extra = [r for r in held if pressed(r, ignore) - {n}]
        line("FAIL" if gaps or extra else "OK", "Held button",
             f"{name(n)}: {gaps} release(s), {len(extra)} of {len(held)} reports with another button")
    if ignore:
        print("\n  Ignored on request: " + ", ".join(name(n) for n in sorted(ignore)))
    return out


def cmd_info(_):
    node, desc, d = find_throttle()
    print(f"Throttle  : {node}  (descriptor: {len(desc)} bytes{'' if len(desc) == 69 else ', 69 expected: please open an issue'})")
    print(f"Readable  : {'yes' if os.access(node, os.R_OK) else 'no, use sudo'}")
    state = fix_loaded()
    print("Fix       : " + ("loaded" if state else "NOT loaded" if state is False else f"unknown, run: {CHECK}"))
    usb = os.path.realpath(d + "/device")
    while usb != "/" and not os.path.exists(usb + "/idVendor"):
        usb = os.path.dirname(usb)
    if usb == "/":
        return
    print(f"USB port  : {os.path.basename(usb)}, {read_file(usb + '/speed')} Mbit/s, "
          f"up to {read_file(usb + '/bMaxPower')}, device version {read_file(usb + '/bcdDevice')}")
    print(f"Autosusp. : {read_file(usb + '/power/control')} ('on' means it never sleeps)")
    print("On the same hub:")
    for sib in sorted(glob.glob(os.path.dirname(usb) + "/*/idVendor")):
        sib = os.path.dirname(sib)
        if sib != usb:
            print(f"  - {read_file(sib + '/product') or read_file(sib + '/idVendor') + ':' + read_file(sib + '/idProduct')}")


def button_list(text):
    try:
        out = frozenset(int(x) for x in text.split(","))
    except ValueError:
        raise argparse.ArgumentTypeError("expected button numbers, e.g. 2 or 2,14")
    if not all(1 <= n <= len(BUTTONS) for n in out):
        raise argparse.ArgumentTypeError(f"button numbers go from 1 to {len(BUTTONS)}")
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
                                epilog="Button numbers: " + ", ".join(f"{i} {b}" for i, b in enumerate(BUTTONS, 1)))
    s = p.add_subparsers(dest="command", required=True)
    s.add_parser("info", help="USB port, neighbours, power management").set_defaults(run=cmd_info)
    for n, run, default, text in (("capture", cmd_capture, "before", "record raw reports, without the fix"),
                                  ("verify", cmd_verify, "after", "guided test, with the fix")):
        q = s.add_parser(n, help=text)
        q.add_argument("--name", default=default, help="label used in the file name (an existing file is overwritten)")
        q.add_argument("--factor", type=float, default=1, help="make the timed steps longer or shorter")
        q.set_defaults(run=run)
    q = s.add_parser("analyze", help="analyze a CSV file again")
    q.add_argument("file")
    q.set_defaults(run=cmd_analyze)
    for q in (s.choices["capture"], s.choices["verify"], s.choices["analyze"]):
        q.add_argument("--ignore", type=button_list, default=frozenset(), metavar="N[,N]",
                       help="worn buttons that trigger by themselves, by number")
    o = p.parse_args()
    try:
        o.run(o)
    except (KeyboardInterrupt, EOFError):
        print("\nInterrupted, nothing was saved.")


if __name__ == "__main__":
    main()
