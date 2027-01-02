# X-56 throttle ghosting fix (Linux)

Fixes the ghost button presses and axis jumps of the **Saitek / Logitech X-56 throttle** (USB `0738:a221`) on Linux.

It comes in two small parts:

- a [HID-BPF](https://docs.kernel.org/hid/hid-bpf.html) program, which repairs the throttle's reports **before** any game sees them;
- a kernel module, which asks the throttle to report all the time instead of only when something changes. Without it, some ghost presses still get through.

There is no script to start before you play, and nothing is stored in the throttle.

> **Status: works for me, needs more testers.** Tested on two Logitech-branded throttles and one PC (CachyOS). See [Test results](#test-results).

## Is this your problem?

Ghost presses on an X-56 have at least two causes, and a throttle can have both.

| | This defect | Broken or pinched wires |
|---|---|---|
| Buttons | all of them work | some are dead, or only work in certain lever positions |
| Ghost presses | very short, on any button, often several at once | probably the same buttons again and again |
| Axes | an axis may jump and come back at once | |
| What helps | this fix | opening the throttle and replacing the wires |

A single button that misbehaves points to a worn contact. This fix cannot help with that either.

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
- It hit 0.3 to 1.9 % of the reports in my captures. The throttle sends up to 125 reports per second.
- By default, the throttle only sends a report when something changes. If nothing moves after a ghost, it **stays pressed**, up to 0.47 s in my captures.
- When the throttle reports all the time, every 8 ms, the next report corrects it: that was true for all 284 corrupted bytes of a test of 2 min 40 s.

Two different throttles do exactly the same thing, so worn parts are an unlikely cause. A firmware bug is likely, but I have not proven it.

Not every X-56 has it, or not as much: another owner recorded [no corrupted byte in 19,577 reports](https://github.com/lambertoalmonacil/Yawbreaker/issues/1). My X-56 stick is clean too: none in 12,432 reports.

## Requirements

- Linux **6.11 or newer**, with HID-BPF enabled (`CONFIG_HID_BPF=y`)
- [`udev-hid-bpf`](https://libevdev.pages.freedesktop.org/udev-hid-bpf/), which loads the program when you plug the throttle in
- `dkms` and the headers of your kernel, to build the module and rebuild it after each kernel update
- `bpftool`, only to check that the program is loaded

| Distribution | Packages |
|---|---|
| Arch | `udev-hid-bpf`, `bpf`, `dkms`, `linux-headers` |
| CachyOS | `udev-hid-bpf`, `bpf`, `dkms`, `linux-cachyos-headers` |
| Fedora | `udev-hid-bpf`, `bpftool`, `dkms`, `kernel-devel` |
| Debian testing / unstable | `udev-hid-bpf`, `bpftool`, `dkms`, `linux-headers-amd64` |

The headers must match the kernel you run (`linux-lts-headers` for `linux-lts`, and so on). I only tested CachyOS.

With **Secure Boot**, the kernel may refuse a module that is not signed with a key you enrolled. Your distribution's DKMS documentation explains how to do that.

### Saitek or Logitech?

Both versions should show up as `0738:a221`, the ID this program looks for. Linux calls them "Mad Catz / Saitek" either way, whatever the label says. Check yours with:

```bash
lsusb -d 0738:
```

The program also checks the format of the reports before it accepts a throttle. If an older model used another format, the program would simply not load.

## Install

Download this repository (`git clone`, or **Code > Download ZIP**) and open a terminal in its folder.

1. Install the repair program:

```bash
sudo udev-hid-bpf install --force dist/0010-Saitek__X56-Throttle.bpf.o
```

2. Install the module:

```bash
sudo dkms add ./module
```

```bash
sudo dkms install hid-x56-throttle/0.9.0
```

3. **Unplug the throttle and plug it in again.** Both parts are only loaded at that moment.

4. Check the repair program. This must print one program:

```bash
sudo bpftool prog show name x56_fix_event
```

5. Check the module. This must print `continuous reports requested`:

```bash
sudo dmesg | grep x56-throttle
```

The module has its own version number. It has not changed since 0.9.0, so it keeps that number.

From then on, both load by themselves, also after a reboot. DKMS rebuilds the module after a kernel update. If ghosts come back one day, run the two checks above first: the throttle keeps working when a part is missing, but without the full fix.

### Update from 0.9.0 to 0.9.1

Only the repair program changed. Download the new version, do step 1 again, then unplug the throttle and plug it in again.

## Uninstall

```bash
sudo dkms remove hid-x56-throttle/0.9.0 --all
```

```bash
sudo rm -r /usr/src/hid-x56-throttle-0.9.0
```

```bash
sudo rm /etc/udev-hid-bpf/0010-Saitek__X56-Throttle.bpf.o
```

```bash
sudo rm /etc/udev/rules.d/99-hid-bpf-0010-Saitek__X56-Throttle.rules
```

```bash
sudo udevadm control --reload
```

Then reboot.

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

Play as usual. If you see a ghost press, press **K1 up** right after it (or choose another button with `--mark`). Stop with Ctrl+C: it lists the very short presses that match the position of the left lever, and those just before each marker. One hour makes a file of about 20 MB with the module, less without it: compress it before you attach it.

Then open a [**Ghost press in game**](../../issues/new?template=ghost-in-game.md) issue and attach the CSV file. Lost presses are welcome there too.

### Please share your results

Good or bad, [open an issue](../../issues/new/choose) with your CSV files. They contain the raw reports and the date and time of the test: no user name, no path, no serial number. I would especially like to hear from owners of an older **Saitek-branded** X-56 (Rhino) and from users of other distributions.

## Test results

Both throttles are Logitech-branded.

**Raw captures, replayed through the repair program:**

| Capture | Reports | Corrupted bytes: before → after | Reports with a ghost press: before → after |
|---|---|---|---|
| Throttle 1, slow | 4004 | 71 → **0** | 19 → **0** |
| Throttle 1, fast | 4485 | 86 → **0** | 24 → **0** |
| Throttle 1, continuous reports | 19814 | 284 → **0** | 79 → **0** |
| Throttle 2, left lever | 3870 | 22 → **0** | 6 → **0** |
| Throttle 2, all axes | 16467 | 117 → **0** | 49 → **0** |

All these files are in [`captures/`](captures), with the commands to redo the replay yourself.

**In game, version 0.9.0, throttle 1:** 4 h 19 min of Elite Dangerous recorded with `x56_watch.py`, in three sessions. 392 presses, no ghost press, neither seen by me nor found in the recordings. The left lever moved off more than 16000 times, and spent 43 minutes on the positions where a ghost looks exactly like a real press.

**Version 0.9.1** only changes how long a press or release of buttons 1 to 4 (E, F, G and I) can wait. It gives the same result as 0.9.0 on that last session of 1057165 reports. I have not played with it yet.

**Earlier versions looked fine too, at first.** The first one published here had 5 clean hours in game, then 4 ghost presses in one evening. The next test version had 12 in half an hour. Version 0.9.0 was built from those recordings, but four hours are not a proof. [Tell me](../../issues/new/choose) if you see one.

**Simulation, version 0.9.0:** 38767 ghosts injected into the lever movements of a real session: no ghost press left, and no real press lost.

**Simulation, version 0.9.1:** 16714 ghosts injected into another session: one short ghost press left (see [Known limits](#known-limits)), and no real press lost. 0.9.0 gives the same result.

**Kernels:** CachyOS 7.4 on the real throttle, and Linux 6.17 and 7.3 in virtual machines with a simulated one.

**Not tested:** a Saitek-branded X-56, this version on throttle 2 (an earlier one was), Secure Boot, and any other PC.

## What is in this repository

| Path | Content |
|---|---|
| [`dist/`](dist) | Compiled program, ready to install, and its checksum |
| [`src/`](src) | Source of the repair program |
| [`module/`](module) | Source of the kernel module, built by DKMS |
| [`tools/`](tools) | `x56_ghost.py`, to measure a throttle and test the fix; `x56_watch.py`, to record it in game |
| [`captures/`](captures) | Real reports from two throttles |
| [`tests/`](tests) | Automatic tests, no throttle needed |

## Known limits

- **Without the module,** a ghost press can still get through when the throttle sends nothing for 25 ms right after it. In that case it looks exactly like a real press.
- A press that could be a ghost is held back until it is confirmed: about 16 ms with the module, up to 25 ms or so without it. Most presses are not delayed.
- A ghost can still show for about 24 ms if it hits exactly 16 ms after the real release of a button of the same group, with the left lever near the value of that group. It happened once in 16714 simulated ghosts, never in game so far.
- Two corrupted reports in a row can make an axis jump for 8 ms, a few times per hour according to the simulation. This does not press any button.
- The left lever may, very rarely, jump by about 5 % for 8 ms. This is another, much rarer defect of the throttle: once in the four hours above.
- If the throttle is reset without being unplugged or suspended, it may stop reporting continuously. Plug it in again.
- It targets the throttle only. The X-56 stick (`0738:2221`) is left alone.

## How it works

**The module** sends one standard USB request, `SET_IDLE`, when the throttle is plugged in and after a suspend. The throttle then sends its state every 8 ms, even when nothing changes. Linux normally switches this off for all HID devices, and a HID-BPF program is not allowed to switch it on.

**The repair program** compares each report with the previous one. A byte that changes **and** looks like the left lever is held back. It is accepted if it is still there later: in the next report for an axis, in two more reports for a button. At 125 reports per second, two corrupted reports in a row do happen.

The rest is about not harming real input:

- "Looks like the left lever" allows for its speed, and for a lever that is just starting to move: the copy may already hold its next position.
- The two levers share bytes 1 and 2, so a doubtful value there is rebuilt from the motion of the levers.
- If the reports stop, a timer lets a press through after 25 ms, so that none gets lost.

The whole rule is in [`src/x56_repair.h`](src/x56_repair.h), about 350 lines of commented C. The module is [one short file](module/hid-x56-throttle.c).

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
- The code and the analysis were written with an AI assistant (Claude). It is kernel-side code: read it before you load it. The kernel's BPF verifier also checks the repair program at load time, but not the module.
- The delay on buttons 1 to 4, fixed in 0.9.1, was found by [lambertoalmonacil](https://github.com/lambertoalmonacil) while porting the repair rule to Rust.
- On Windows, [Yawbreaker](https://github.com/lambertoalmonacil/Yawbreaker) (1.7.0 or newer) includes that port. [x56-ghost-buster](https://github.com/eyildirir/x-56-ghost-buster) filters ghost presses with a different approach.

Not affiliated with Logitech, Saitek or Mad Catz.

## License

[GPL-2.0-only](LICENSE), with one exception: the repair rule, [`src/x56_repair.h`](src/x56_repair.h), is **GPL-2.0-or-later**, so that GPL-3.0 projects can use it too, for a Windows version for example. It is plain C and does not depend on Linux.
