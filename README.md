# X-56 throttle ghosting fix (Linux)

Fixes the ghost button presses and axis jumps of the **Saitek / Logitech X-56 throttle** (USB `0738:a221`) on Linux.

It is a small [HID-BPF](https://docs.kernel.org/hid/hid-bpf.html) program. The kernel repairs the throttle's reports **before** any game sees them. Nothing runs in the background, there is nothing to start before you play, and nothing is written to the throttle.

> **Status: works for me, needs more testers.** Tested on two Logitech-branded throttles and one PC (CachyOS). See [Test results](#test-results).

## Is this your problem?

**Probably yes** if several switches flicker for a split second while you move the throttle, or if an axis jumps and comes back at once.

**Probably not** if a single button misbehaves, or if a function is completely dead. That points to a worn contact or a broken wire, and this fix cannot help.

[Measure it](#measure-your-throttle) to be sure. It takes about 4 minutes and needs no installation.

## What goes wrong

The throttle sends 13-byte reports. Now and then, one byte is replaced by a copy of the left lever's position, sampled slightly later:

```text
                       buttons 21-28
                             |
before   01 fd 0f 00 00     00     20 88 80 82 80 21 00
ghost    f9 fc 0f 00 00     f2     20 88 80 82 80 21 00    five "buttons" pressed at once
after    ea fc 0f 00 00     00     20 88 80 82 80 21 00
         ^
         left lever: f9, then ea. The copy (f2) lies in between.
```

- It hits any byte, so it can press buttons on the base and on the grip, or move any axis.
- It hit 0.6 to 1.9 % of the reports in my captures. The throttle sends up to 125 reports per second.
- If nothing moves afterwards, the throttle sends nothing more and the ghost **stays pressed**, up to 0.47 s in my captures.

Two different throttles do exactly the same thing, so worn parts are an unlikely cause. A firmware bug is likely, but I have not proven it.

## Requirements

- Linux **6.11 or newer**, with HID-BPF enabled (`CONFIG_HID_BPF=y`)
- [`udev-hid-bpf`](https://libevdev.pages.freedesktop.org/udev-hid-bpf/), which loads the program when you plug the throttle in
- `bpftool`, only to check that the program is loaded

| Distribution | Packages |
|---|---|
| Arch, CachyOS | `udev-hid-bpf`, `bpf` |
| Fedora | `udev-hid-bpf`, `bpftool` |
| Debian testing / unstable | `udev-hid-bpf`, `bpftool` |

I only tested the Arch packages.

### Saitek or Logitech?

Both versions should show up as `0738:a221`, the ID this program looks for. Linux calls them "Mad Catz / Saitek" either way, whatever the label says. Check yours with:

```bash
lsusb -d 0738:
```

The program also checks the format of the reports before it accepts a throttle. If an older model used another format, the program would simply not load.

## Install

1. Download `dist/0010-Saitek__X56-Throttle.bpf.o`, or [build it yourself](#build).
2. In the folder that holds the file:

```bash
sudo udev-hid-bpf install --force ./0010-Saitek__X56-Throttle.bpf.o
```

3. **Unplug the throttle and plug it in again.** The program is only loaded at that moment.
4. Check that it is loaded. This must print one program:

```bash
sudo bpftool prog show name x56_fix_event
```

From then on it loads by itself, also after a reboot. A kernel update normally changes nothing. If ghosts come back one day, run the check above first: when the kernel refuses the program, the throttle still works, but without the fix.

## Uninstall

```bash
sudo rm /etc/udev-hid-bpf/0010-Saitek__X56-Throttle.bpf.o
```

```bash
sudo rm /etc/udev/rules.d/99-hid-bpf-0010-Saitek__X56-Throttle.rules
```

```bash
sudo udevadm control --reload
```

Then plug the throttle in again.

## Measure your throttle

`tools/x56_ghost.py` needs Python 3.8+ and nothing else. It only reads. If access is refused, use `sudo`.

**Without the fix**, record the raw reports:

```bash
python3 tools/x56_ghost.py capture --name before
```

**With the fix**, run the guided test. It also checks that no real press gets lost:

```bash
python3 tools/x56_ghost.py verify --name after
```

If a worn button triggers by itself, exclude it with `--ignore` and its number. `--help` lists the numbers.

To unload the fix until the throttle is plugged in again:

```bash
sudo sh -c 'for d in /sys/bus/hid/devices/0003:0738:A221.*; do udev-hid-bpf remove "$d"; done'
```

## Catch a ghost press in game

Some ghosts are too rare for a test of a few minutes. `tools/x56_watch.py` records the throttle while you play. Keep it in the same folder as `x56_ghost.py`:

```bash
python3 tools/x56_watch.py
```

Play as usual. If you see a ghost press, press **K1 up** right after it (or choose another button with `--mark`). Stop with Ctrl+C: it lists the presses that are too short to be real, and those just before each marker. One hour makes a file of about 2 MB.

Then open a [**Ghost press in game**](../../issues/new?template=ghost-in-game.md) issue and attach the CSV file. Lost presses are welcome there too.

### Please share your results

Good or bad, [open an issue](../../issues/new/choose) with your CSV files. They contain the raw reports and the date and time of the test: no user name, no path, no serial number. I would especially like to hear from owners of an older **Saitek-branded** X-56 (Rhino) and from users of other distributions.

## Test results

Both throttles are Logitech-branded.

**Raw captures, replayed through the fix:**

| Capture | Reports | Corrupted bytes: before → after | Reports with a ghost press: before → after |
|---|---|---|---|
| Throttle 1, slow | 4004 | 71 → **0** | 19 → **0** |
| Throttle 1, fast | 4485 | 86 → **0** | 24 → **0** |
| Throttle 2, left lever | 3870 | 22 → **0** | 6 → **0** |
| Throttle 2, all axes | 16467 | 117 → **0** | 49 → **2** |

The two remaining reports are one single ghost of about 16 ms. All these files are in [`captures/`](captures), with the commands to redo the replay yourself.

**In game, this version, throttle 1:** 54 minutes of Elite Dangerous recorded with `x56_watch.py`, left lever mostly at its stop. 78 presses, all between 128 and 392 ms: no ghost press seen, by me or in the recording.

The previous version let two very short presses through (8 and 16 ms) in a similar session of 66 minutes. They were almost certainly ghosts, and they are the reason for this version.

**Guided tests, previous version, throttle 1** (two runs, 16267 reports): no ghost press, no lever jump, 120 short presses out of 120 seen and released.

**Suspend and resume:** the previous version was still loaded afterwards (one try).

**Kernels:** this version was also tested in virtual machines with Linux 6.17 and 7.3, on a simulated throttle.

**Not tested:** a Saitek-branded X-56, this version live on throttle 2 (an earlier one was), and any other PC.

## What is in this repository

| Path | Content |
|---|---|
| [`dist/`](dist) | Compiled program, ready to install, and its checksum |
| [`src/`](src) | Source: the kernel program and the repair rule |
| [`tools/`](tools) | `x56_ghost.py`, to measure a throttle and test the fix; `x56_watch.py`, to record it in game |
| [`captures/`](captures) | Real reports from two throttles |
| [`tests/`](tests) | Automatic tests, no throttle needed |

## Known limits

- A rare ghost can still get through when the left lever rests near its stop **and** the throttle sends nothing for 25 ms right after it. In that case it looks exactly like a real press.
- While the levers move, a real press may arrive one report (8 ms) late. With the left lever near its stop, a press of some buttons may arrive up to 25 ms late.
- The right lever may be off by a few percent for a single report when its byte was corrupted.
- If you close and reopen the throttle within 30 s, the very first report may be wrong.
- It targets the throttle only. The X-56 stick (`0738:2221`) is left alone.

## How it works

A byte that changes **and** looks like the left lever is held back for one report. It is accepted if it is still there in the next one. The rest is about not harming real input:

- A single button that changes while nothing else does is nearly always a real press, and goes through at once. The exception is when it could be a copy of the left lever: resting at 1, for example, the lever looks just like H or TGL1 down. That press waits for the next report, or for 25 ms if none comes.
- The two levers share bytes 1 and 2, so a doubtful value there is rebuilt from the motion of the levers.

The whole rule is in [`src/x56_repair.h`](src/x56_repair.h), about 350 lines of commented C. The timer is in the [kernel program](src/0010-Saitek__X56-Throttle.bpf.c).

## Build

You need `clang`, `llvm`, `bpftool` and the `libbpf` headers. On Arch: `clang`, `llvm`, `bpf`, `libbpf`.

```bash
make
```

The result is `build/0010-Saitek__X56-Throttle.bpf.o`. To run the tests, which need no throttle:

```bash
make test
```

## Credits

- By [Lofwyr](https://github.com/Lofwyr-ch): idea, captures and all the testing on real hardware.
- The code and the analysis were written with an AI assistant (Claude). It is kernel-side code: read it before you load it. The kernel's BPF verifier also checks it at load time.
- On Windows, [x56-ghost-buster](https://github.com/eyildirir/x-56-ghost-buster) filters ghost presses with a different approach.

Not affiliated with Logitech, Saitek or Mad Catz.

## License

[GPL-2.0-only](LICENSE)
