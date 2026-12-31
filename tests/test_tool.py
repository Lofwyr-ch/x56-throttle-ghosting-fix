#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Tests the tools without a throttle: synthetic reports, then full guided runs on a fake device."""
import contextlib
import io
import os
import random
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import x56_ghost as g  # noqa: E402
import x56_watch as w  # noqa: E402

DESC = bytes.fromhex("05010904")


def make(left, right=1023, buttons=()):
    v = left | right << 10 | sum(1 << (n + 19) for n in buttons)
    return bytearray(v.to_bytes(7, "little") + bytes([137, 128, 130, 127, 33, 0]))


def sweep(n, defect=0.0, worn=False, seed=1):
    rng, x, d, out = random.Random(seed), 500, 1, []
    for k in range(n):
        y = x + d * rng.randint(8, 20)
        if not 0 <= y <= 1023:
            d, y = -d, max(0, min(1023, y))
        r = make(x, x, (2,) if worn and k % 40 == 0 else ())
        if rng.random() < defect:
            r[rng.randint(3, 12)] = (x + y) // 2 & 255
        out.append(bytes(r))
        x = y
    return out


def quiet(f, *a):
    with contextlib.redirect_stdout(io.StringIO()) as s:
        res = f(*a)
    return res, s.getvalue()


def rows(reports):
    return [("motion", k * 0.008, r) for k, r in enumerate(reports)]


def test_analysis():
    assert "HAS the defect" in quiet(g.analyze, rows(sweep(4000, defect=0.01)))[1]
    assert "looks healthy" in quiet(g.analyze, rows(sweep(4000)))[1]
    assert "worn contact" in quiet(g.analyze, rows(sweep(4000, worn=True)))[1]
    flick = sweep(4000)  # one quick move of the mini-stick is not a fault
    flick[100] = flick[100][:9] + bytes([flick[100][9] + 40]) + flick[100][10:]
    assert "looks healthy" in quiet(g.analyze, rows(flick))[1]
    assert not g.glitches(rows(sweep(4000, worn=True)), {2})
    jump = sweep(200)
    jump[100] = bytes(make((g.levers(jump[100])[0] + 256) % 1024, g.levers(jump[100])[1]))
    assert len(g.lever_jumps(rows(jump))) == 1


def test_watch():
    """One real press, one 8 ms ghost, one marker, then the throttle is unplugged."""
    a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    a.setblocking(False)
    for held in ((), (5,), (), (28,), ()):
        b.send(bytes(make(1, buttons=held)))
    b.close()
    out = io.StringIO()
    reports, text = quiet(w.record, a.fileno(), out, 28)
    assert len(reports) == 5 and out.getvalue().count("play;") == 5 and "MARKER" in text
    times = (0, 1, 1.2, 9, 9.3, 20, 20.008, 25, 25.3)
    downs = ((), (13,), (), (5,), (), (13,), (), (28,), ())
    rs = [("play", t, bytes(make(1, buttons=d))) for t, d in zip(times, downs)]
    assert [round(p[1], 3) for p in w.presses(rs)] == [.2, .3, .008, .3]
    text = quiet(w.summary, rs, 28)[1]
    assert "4 presses, 1 marker(s)" in text and "probably ghosts: 1" in text and "   8 ms" in text
    # just as short, but nothing like the left lever: a quick tap, not a ghost
    rs = [("play", t, bytes(make(1000, buttons=d))) for t, d in ((0, ()), (1, (13,)), (1.03, ()))]
    text = quiet(w.summary, rs, 28)[1]
    assert "probably ghosts: none" in text and "Other presses that short: 1" in text


def test_captures():
    """The real captures: known number of corrupted bytes, and none left after the fix."""
    top = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
    replay = os.path.join(top, "build", "replay")
    for file, ignore, expected, ghosts_left in (("throttle1-slow-raw", (), 71, 0), ("throttle1-fast-raw", (), 86, 0),
                                                ("throttle2-left-lever-raw", (), 22, 0),
                                                ("throttle2-all-axes-raw", (2,), 117, 0), ("throttle1-continuous-raw", (), 284, 0), ("throttle1-with-fix", (), 0, None)):
        path, ignore = os.path.join(top, "captures", file + ".csv"), frozenset(ignore)
        assert sum(c[2] for c in g.glitches(g.without_presses(g.load(path)), ignore)) == expected, file
        if ghosts_left is None or not os.path.exists(replay):
            continue
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "repaired.csv")
            with open(path) as i, open(out, "w") as o:
                subprocess.run([replay], stdin=i, stdout=o, check=True)
            fixed = g.load(out)
        assert not any(c[2] for c in g.glitches(fixed, ignore)), file
        assert sum(bool(g.pressed(r, ignore)) for _, _, r in fixed) == ghosts_left, file
        assert not g.lever_jumps(fixed), file


class Fake:
    """Plays both the throttle and the user."""

    def __init__(self, scenario):
        self.scenario = scenario
        self.dev, ours = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        ours.setblocking(False)
        self.fd = ours.detach()
        self.key_r, self.key_w = os.pipe()
        self.out, self.pos = "", 0

    def write(self, s):
        self.out += s
        return len(s)

    def flush(self):
        pass

    def wait(self, pattern):
        end = time.monotonic() + 20
        while time.monotonic() < end:
            m = re.compile(pattern).search(self.out, self.pos)
            if m:
                self.pos = m.end()
                return m
            time.sleep(0.002)
        raise AssertionError(f"never saw {pattern!r}")

    def enter(self):
        os.write(self.key_w, b"\n")

    def play(self, reports, pause=0.0004):
        for r in reports:
            self.dev.send(bytes(r))
            time.sleep(pause)

    def user_verify(self):
        s = self.scenario
        self.wait("start\\.\\.\\.")
        self.enter()
        self.play(sweep(1300, defect=s.get("defect", 0)))
        self.wait("Rest .*start\\.\\.\\.")
        self.enter()
        for stop in (1023, 0):
            self.wait("ready\\.\\.\\.")
            self.play([make(512), make(stop, stop)])
            time.sleep(0.05)
            self.enter()
            for n in g.TESTED:
                self.wait(re.escape(g.name(n)) + " +")
                if (stop, n) == s.get("lost"):
                    self.enter()
                    continue
                self.play([make(stop, stop, (n,)), make(stop, stop)], 0.03)
        self.wait("letting go of the button\\.\\.\\.")
        self.play([make(0, 0, (1,))])
        self.enter()
        x = sweep(500)
        self.play([make(*g.levers(r), (1,)) for r in x])

    def user_capture(self):
        for k in range(4):
            self.wait("start\\.\\.\\.")
            self.enter()
            time.sleep(0.55)
            self.play(sweep(600, defect=0.02, seed=k))


def guided(user, argv, scenario):
    fake = Fake(scenario)
    failed = []

    def run_user():
        try:
            getattr(fake, user)()
        except Exception as e:  # shown by the main thread
            failed.append(e)

    saved = sys.stdin, sys.argv, os.getcwd(), g.open_throttle, g.fix_loaded, sys.stdout
    with tempfile.TemporaryDirectory() as tmp:
        try:
            os.chdir(tmp)
            sys.stdin, sys.argv, sys.stdout = os.fdopen(fake.key_r), ["x56_ghost.py"] + argv, fake
            g.open_throttle = lambda: (fake.fd, "/dev/fake", DESC)
            g.fix_loaded = lambda: argv[0] == "verify"
            t = threading.Thread(target=run_user, daemon=True)
            t.start()
            g.main()
            t.join(5)
            files = {f: g.load(f) for f in os.listdir(".")}
        finally:
            sys.stdin, sys.argv, cwd, g.open_throttle, g.fix_loaded, sys.stdout = saved
            os.chdir(cwd)
    assert not failed, failed
    return fake.out, files


def test_verify():
    out, files = guided("user_verify", ["verify", "--factor", "0.03"], {})
    result = out[out.index("RESULT"):]
    assert "FAIL" not in result and "CHECK" not in result and "REDO" not in result.replace("REDO   Ghosts", ""), result
    assert result.count("30 of 30") == 2, result
    assert "x56-verify-after.csv" in files

    out, _ = guided("user_verify", ["verify", "--factor", "0.03"], dict(lost=(0, 13)))
    assert "29 of 30" in out and "lost: TGL1 down" in out, out[-1500:]

    out, _ = guided("user_verify", ["verify", "--factor", "0.03"], dict(defect=0.05))
    assert re.search("FAIL +Corrupted bytes", out), out[-1500:]


def test_capture():
    out, files = guided("user_capture", ["capture", "--factor", "0.02"], {})
    assert "HAS the defect" in out, out[-1500:]
    assert len(files["x56-capture-before.csv"]) > 1500


if __name__ == "__main__":
    for t in (test_analysis, test_watch, test_captures, test_capture, test_verify):
        t()
        print(f"ok   {t.__name__}")
