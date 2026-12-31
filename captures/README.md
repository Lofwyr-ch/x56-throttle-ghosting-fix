# Captures

Real reports from two X-56 throttles, read from `hidraw`. One line per report: `phase;time;report`.

- `time` is in seconds, starting at 0 for each file. The real date was removed.
- `report` is the 13-byte USB report in hexadecimal. The layout is described in [`src/x56_repair.h`](../src/x56_repair.h).
- There is nothing else in these files.

| File | Fix loaded | Reports | Corrupted bytes |
|---|---|---|---|
| `throttle1-slow-raw.csv` | no | 4004 | 71 |
| `throttle1-fast-raw.csv` | no | 4485 | 86 |
| `throttle2-left-lever-raw.csv` | no | 3870 | 22 |
| `throttle2-all-axes-raw.csv` | no | 16467 | 117, with `--ignore 2` |
| `throttle1-continuous-raw.csv` | no, but continuous reports | 19814 | 284 |
| `throttle1-with-fix.csv` | **yes** (an early version) | 7599 | 0 |

On throttle 2, the push button of the F wheel is worn and triggers when the wheel turns. Those presses are real contacts, not the defect, hence `--ignore 2`.

## Check it yourself

From the top folder of the repository, analyze a raw capture:

```bash
python3 tools/x56_ghost.py analyze captures/throttle1-fast-raw.csv
```

Run it through the fix, exactly the same code as in the kernel program:

```bash
make replay IN=captures/throttle1-fast-raw.csv OUT=repaired.csv
```

Then analyze the result:

```bash
python3 tools/x56_ghost.py analyze repaired.csv
```
