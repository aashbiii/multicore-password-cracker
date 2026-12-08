# Multi-Core Password Cracker

**Parallel Computing project — Team 6.** A Flask web app that demonstrates
parallel brute-forcing of a password hash across multiple CPU cores using
Python's `multiprocessing`. It is an **educational demo**: it only ever cracks
a password **you type into the page**, and it never touches real accounts,
files, or external systems.

> **Project page:** https://aashbiii.github.io/multicore-password-cracker/

![Six workers racing — one has found the password and turned green while the others stop](docs/img/cracked.jpg)

It does three things:

1. **Live cracking view** — one animated box per worker process, each showing
   the candidate it is currently hashing (a rolling combination-lock odometer),
   its slice progress and its rate. A speed slider lets you watch in slow
   motion and change speed *while it runs*.
2. **Realistic workload** — like a real cracker, each worker only has the
   **hash** of the secret (MD5 / SHA-1 / SHA-256). It hashes every guess and
   compares digests; a match recovers the plaintext. Two attack strategies,
   each a different parallel decomposition:
   - **brute-force** — generate every candidate; split the *index range*.
   - **dictionary** — try a bundled wordlist; split the *word list*.
3. **Scaling study** — a one-click **strong-scaling** experiment that times a
   fixed hashing workload at 1, 2, 4, … workers and plots **speedup &
   efficiency vs. cores** against the ideal line and **Amdahl's law**.

> No MPI is required. "Multicore" means the cores of one machine, which is
> exactly what `multiprocessing` targets (one OS process per core, each with
> its own interpreter, so the GIL is sidestepped). MPI is for spreading work
> across *multiple networked machines* — overkill here.

---

## Requirements

- Python **3.10+**
- `Flask` (only third-party dependency); everything else is standard library
  (`multiprocessing`, `hashlib`, `time`).

```powershell
pip install -r requirements.txt
```

## How to run

```powershell
python server.py
```

Open **http://127.0.0.1:5000**.

1. Type a short **target** (4–5 chars recommended), pick a **charset**, an
   **attack** (brute-force or dictionary) and a **hash** algorithm.
   (In dictionary mode it finds the target only if the word is in `wordlist.txt`
   — try `password`, `admin`, `cat1`, `qwerty`, `iloveyou`.)
2. Choose **workers** and a **mode**:
   - **slow-mo** — watch every guess; drag the **speed** slider (1–60 guesses/s
     per worker) live.
   - **race (full speed)** — workers run flat out, then a sequential baseline is
     timed for a truthful speedup.
3. Press **START**. Press **📊 Scaling study** any time for the speedup curve.

---

## File layout

| File                   | Role                                                        |
| ---------------------- | ----------------------------------------------------------- |
| `engine.py`            | Index ↔ candidate math, slicing, hashing, shared search loop |
| `runner.py`            | Real multiprocessing workers + the scaling sweep (Pool)      |
| `server.py`            | Flask app, SSE streaming, `/scaling` endpoint — **entry point** |
| `templates/index.html` | Single-page UI                                              |
| `static/style.css`     | Modern dashboard theme                                      |
| `static/app.js`        | SSE client, odometer animation, scaling chart (inline SVG)  |
| `wordlist.txt`         | Bundled dictionary (~4,200 common passwords + variants) |
| `sequential.py` / `parallel.py` / `benchmark.py` | CLI tools (plaintext) for quick checks |

---

## How it works

### 1. The indexed search space (decomposition)

Every candidate is a number in **base-N**, `N = len(charset)`. For length `L`
there are `N ** L` candidates, indexed `0 .. N**L - 1`. The whole space is one
contiguous integer range, so we split the work by cutting that range into **W
equal contiguous slices**, one per worker — complete coverage, balanced load.
This is deliberately *not* "split by first letter" (which under-covers the
space and unbalances the load).

**Two decomposition strategies.** The app shows both:

- **Brute-force → index-range partitioning.** The candidates are generated on
  the fly, so there is no list to hold — we split the integer range `0 .. N**L`.
- **Dictionary → list partitioning.** The candidates are a fixed wordlist, so
  we split the *list* into `W` contiguous slices (`words 0–703`, `703–1406`, …)
  and give one slice to each worker.

Same idea (equal contiguous slices, one per worker), applied to two different
"shapes" of problem — a nice contrast for the report.

### 2. Real cores, not threads

Brute-forcing + hashing is CPU-bound, so threads would serialise on the GIL.
`multiprocessing` gives each worker its own interpreter/core, so it runs truly
in parallel.

### 3. Realistic hash cracking

The server hashes your password once and hands the workers only the **digest**
(the plaintext is masked in the UI). Each worker hashes its candidates and
compares digests — the way real password cracking works. Hashing also makes the
per-candidate cost real CPU work, which is what makes the speedups meaningful.

### 4. Coordination & live view

- A shared `multiprocessing.Event` is the **stop/found flag**: the first worker
  to match sets it and the others stop early.
- A `multiprocessing.Queue` streams `{worker id, candidate, checked, status}`
  back to Flask, which relays it to the browser over **Server-Sent Events**.
  The UI animates with `requestAnimationFrame`, so it never blocks.
- A shared `multiprocessing.Value` holds the slow-mo rate; the slider POSTs to
  `/speed`, adjusting speed **while workers run**.

### 5. Scaling study (the parallel-computing analysis)

`/scaling` runs a **strong-scaling** experiment: a *fixed* number of candidates
(default 1.2M) is hashed at each worker count, and the wall time is measured.
To keep the numbers about *computation* rather than process startup, it uses a
**single pre-warmed process `Pool`** and hands it exactly `W` equal chunks, so
only `W` workers are busy and startup cost is excluded from the timing.

It reports, for each `W`:

- **Speedup** `S(W) = T(1) / T(W)`
- **Efficiency** `E(W) = S(W) / W`
- An estimate of the **serial fraction `f`** and the **Amdahl's-law ceiling**
  `1/f` (max speedup with infinite cores).

The chart plots the measured curve against the ideal (linear) line and the
Amdahl curve. Efficiency falls as workers grow — the expected result — because
fixed overhead (spawn, queue, scheduling) is spread over less work per core.

Example run on a 12-core machine (SHA-256, 1.2M candidates):

| Workers | Time | Speedup | Efficiency |
| ------- | ---- | ------- | ---------- |
| 1  | 2.06s | 1.00× | 100% |
| 2  | 1.19s | 1.73× | 87%  |
| 4  | 0.75s | 2.77× | 69%  |
| 8  | 0.51s | 4.04× | 50%  |
| 12 | 0.43s | 4.82× | 40%  |

(Serial fraction f ≈ 13%, Amdahl ceiling ≈ 7×. Numbers vary by CPU and load.)

---

## Notes & tips

- Keep live-crack targets to **4–5 characters** so the space stays watchable.
  Slow-mo is for *seeing* the mechanism; at a few guesses/second it won't reach
  a deep match — put the target early in the charset for a quick slow-mo win.
- The **Race** mode's speedup is poor for an instant find (spawn cost dominates)
  — that's why the **Scaling study** is the proper speedup demonstration.
- The CLI tools (`sequential.py`, `parallel.py`, `benchmark.py`) use a plaintext
  compare for quick terminal checks; the web app is the hash-cracking deliverable.
