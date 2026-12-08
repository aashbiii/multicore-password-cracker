# Multi-Core Password Cracker — Learning Report & Presentation Script
### Parallel Computing · Group 6

> A study + presentation aid (not for submission). Part A explains the project
> so anyone can learn it; Part B splits the presentation into equal speaking
> parts for the six of us, with a timed live-demo slot.

**Team:** Farsan · Ashbi · Joshua · Novelia · Alan · Tom Geo

---

# PART A — Learning Report

## 1. Introduction
A **password cracker** tries every possible password until one matches. Doing
this on a single CPU core is slow because modern computers have *many* cores
sitting idle. This project is a **parallel computing demonstration**: it splits
the guessing work across multiple CPU cores using Python's `multiprocessing`,
shows each core working **live** in the browser, and **measures** how much
faster parallel execution is. It only ever cracks a password *you type into the
app* — it is a teaching demo, not a tool against real systems.

## 2. The problem, and why parallel computing helps
If a password has length `L` and can use `N` different characters, the number
of possible passwords is `N ^ L`. This grows explosively:

- 4 characters from a 40-symbol set = 40⁴ = **2,560,000** possibilities.
- 6 characters = 40⁶ ≈ **4 billion**.

One core checks these one-by-one. The work, however, is **embarrassingly
parallel**: every guess is independent, so if we have `W` cores we can, in
principle, finish about `W` times faster. That is the whole idea.

## 3. Key idea — the "indexed search space"
To split work cleanly we give every candidate a **number**. We treat a
candidate as a number written in **base-N** (where `N = len(charset)`):

```
index 0            -> "aaaa"
index 1            -> "aaab"
...
index N^L - 1      -> "____"   (last symbol repeated)
```

Two helper functions convert back and forth:
- `index_to_candidate(i)` → the password string for index `i`
- `candidate_to_index(s)` → the index for a string

Now the **entire search space is just the integer range `0 … N^L − 1`**.

## 4. Decomposition — splitting the work
Because the space is one contiguous range of integers, dividing it is easy:
cut the range into **W equal, contiguous slices**, one per worker.

```
Worker 0: indexes        0 …   427,000
Worker 1: indexes  427,000 …   854,000
Worker 2: indexes  854,000 … 1,281,000   ...
```

This gives **complete coverage** (no gaps) and **balanced load** (each worker
does an equal amount). We deliberately do **not** "split by first letter"
(A–F, G–L …) — that under-covers the space and unbalances the work when some
letters are rarer than others.

The app shows **two decomposition strategies**:
- **Brute-force → index-range partitioning** (split the integer range above).
- **Dictionary → list partitioning** (split a wordlist of common passwords into
  equal chunks). Same idea, different "shape" of problem.

## 5. Multiprocessing, not threads (the GIL)
Python has a **Global Interpreter Lock (GIL)**: only one thread can run Python
code at a time. So for CPU-heavy work, *threads take turns on one core* and give
**no speedup**. We therefore use **`multiprocessing`**, which starts a separate
**process** (its own Python interpreter) per worker. Separate processes are not
limited by the GIL, so they truly run **at the same time on different cores**.

> "Multicore" = the cores of one machine → `multiprocessing`. We did **not**
> need MPI, which is for spreading work across *many networked machines*.

## 6. Coordination and the live view
The worker processes must cooperate. We use three standard multiprocessing
tools:

| Tool | Purpose |
|---|---|
| `multiprocessing.Event` | A shared **"found" flag**. The first worker to match sets it; the others see it and **stop early**. |
| `multiprocessing.Queue` | Workers **send messages** back (which guess, how many checked, found/stopped). |
| `multiprocessing.Value` | A shared number for the **live speed** control. |

A small **Flask** web server runs the workers and forwards their messages to the
browser using **Server-Sent Events (SSE)**. The page draws one animated box per
worker, so you *watch* each core working. The UI never freezes because it reads
messages in the background.

## 7. Realistic workload — hashing
Real systems never store your password; they store its **hash** (a one-way
fingerprint). A real cracker only has the hash, so it must **hash each guess**
and compare. Our app does exactly this: it hashes the target once (**MD5 /
SHA-1 / SHA-256**), hides the plaintext, and each worker hashes its candidates
and compares digests. A match recovers the password. Hashing also makes each
guess *real CPU work*, which is what makes the speed-up measurements meaningful.

## 8. Measuring performance — speedup, efficiency, Amdahl's law
The **Scaling study** button runs the *same* fixed workload with 1, 2, 4, 8, …
workers and times each. From the times we compute:

- **Speedup** `S(W) = T(1) / T(W)` — how many times faster with `W` workers.
- **Efficiency** `E(W) = S(W) / W` — how well each extra core is used.

Example measured on a 12-core machine (SHA-256, 1.2 million candidates):

| Workers | Time | Speedup | Efficiency |
|--------:|-----:|--------:|-----------:|
| 1  | 2.06 s | 1.00× | 100% |
| 2  | 1.19 s | 1.73× | 87% |
| 4  | 0.75 s | 2.77× | 69% |
| 8  | 0.51 s | 4.04× | 50% |
| 12 | 0.43 s | 4.82× | 40% |

Notice the speedup is **less than ideal** (12 cores ≠ 12×). That is
**Amdahl's law**: every program has a **serial fraction `f`** (setup, starting
processes, messaging) that cannot be parallelised. The best possible speedup is
`1 / f`. Here `f ≈ 13%`, so the ceiling is about **7×** no matter how many
cores we add. Efficiency drops as workers grow because that fixed cost is spread
over less work per core.

## 9. What we learned / limitations
- Parallelism gives real, measurable speedups on CPU-bound work — but overhead
  and the serial fraction cap it (Amdahl).
- Choosing the **right decomposition** (equal slices) matters for balance.
- Processes beat threads in Python for CPU work because of the GIL.
- Limitations: it's a single machine (no cluster/MPI); the demo uses short
  passwords; and the live "slow-motion" view is deliberately throttled, so it is
  for *seeing* the mechanism, not for timing.

## 10. Conclusion
The Multi-Core Password Cracker turns an abstract idea — "use many cores to go
faster" — into something you can **watch and measure**. It demonstrates task
decomposition, true multiprocessing, inter-process coordination, a realistic
hashing workload, and a proper speedup/efficiency/Amdahl analysis. The scaling
numbers are the proof that the work genuinely runs in parallel: a speedup above
1× is impossible unless multiple cores are working at once.

---

# PART B — Presentation Script (6 speakers, equal parts)

**Suggested total: ~15 minutes** — six talks of ~2 minutes each, plus ~3 minutes
of live demo woven in (marked 🖥️). Farsan's part is a **pre-recorded clip** (📹),
played after the introduction, because she can't be in college. Keep each part
to roughly equal length.

| # | Speaker | Section | Time |
|---|---------|---------|------|
| 1 | **Novelia** | Introduction & the problem *(start)* | 2:00 |
| 2 | **Farsan** 📹 | Decomposition & multiprocessing *(recorded)* | 2:00 |
| 3 | **Alan** | Coordination & the live view | 2:00 |
| 4 | **Ashbi** | 🖥️ Live demo: slow-motion & race | 2:30 |
| 5 | **Tom Geo** | 🖥️ Hashing & dictionary attack | 2:30 |
| 6 | **Joshua** | 🖥️ Scaling study, results & conclusion *(end)* | 2:30 |

> Tip: open the app (`python server.py` → http://127.0.0.1:5000) **before** you
> start, so the demo is one click away. Have **Farsan's recording cued up** ready
> to play after Novelia. The 🖥️ demo steps are in the run-sheet at the end.

---

### 1 · Novelia — Introduction & the problem  *(≈2:00, start)*
"Good morning everyone. We're Group 6, and our project is a **Multi-Core
Password Cracker** — a demonstration of parallel computing. One of our teammates,
**Farsan**, couldn't be here in person, so you'll see a short **recorded clip**
from her in a moment.

A password cracker simply tries every possible password until one matches. The
problem is *size*: a password of length L using N symbols has N-to-the-L
possibilities. Just four characters from forty symbols is already **2.5 million**
guesses; six characters is **over four billion**. On a single CPU core, checking
them one at a time is painfully slow.

But here's the key observation: each guess is **completely independent** of the
others. That makes this an *embarrassingly parallel* problem — the perfect
candidate for parallel computing. If we have, say, 6 CPU cores, we can split the
work six ways and finish roughly six times faster.

So our goal was threefold: **divide** the password search across multiple cores,
**show it happening live** so you can actually see the cores working, and
**measure** how much faster parallel really is. And to be clear — this only
cracks a password *we type into the app*; it's purely educational.

Let's play Farsan's clip now — she explains *how* we split the work and why we
use multiprocessing."

**▶ Play Farsan's recording.**

---

### 2 · Farsan — Decomposition & multiprocessing  *(📹 recorded, ≈2:00)*
"Hi everyone, Farsan here — I couldn't make it in person, so this part is
recorded. Let me explain the clever bit: **how** we divide the work.

We give every possible password a **number**. We treat each candidate as a
number in base-N — so index 0 is 'aaaa', index 1 is 'aaab', and so on up to the
last combination. This means the whole search space is just **one range of
integers**, from 0 up to N-to-the-L.

Dividing a range of numbers is trivial: we cut it into **equal contiguous
slices**, one per worker. Worker 0 takes the first slice, worker 1 the next, and
so on. Every candidate is covered exactly once, and every worker gets an equal
amount of work — balanced load. Importantly, we do **not** split by first letter,
which would leave gaps and unbalance the work.

Now, why **multiprocessing** and not threads? Python has something called the
**GIL** — the Global Interpreter Lock — which only lets one thread run Python
code at a time. So threads would just take turns on one core and give us *no*
speedup. Instead, `multiprocessing` starts a **separate process per worker**,
each with its own interpreter, so they genuinely run on different cores at the
same time. That's the heart of the project.

Back to the team — Alan will explain how these separate processes talk to each
other."

---

### 3 · Alan — Coordination & the live view  *(≈2:00)*
"Thanks Farsan. Once we have several worker processes running, they need to
**cooperate** — and we use three standard multiprocessing tools for that.

First, a shared **Event** — think of it as a single 'found!' flag that every
worker can see. The moment one worker finds the password, it sets the flag, and
all the other workers notice and **stop immediately** instead of wasting time.

Second, a **Queue** — a mailbox the workers use to **send messages back**: which
guess they're on, how many they've checked, and whether they found it.

Third, a shared **Value** that holds the speed, so we can slow the workers down
and watch them.

Now, how do you *see* all this? We run a small **Flask web server**. It starts
the workers and forwards their messages to the browser using **Server-Sent
Events** — a live stream. The page then draws **one animated box per worker**.
And because it reads the stream in the background, the page never freezes.

So we have real parallel processes, coordinating through an Event and a Queue,
streamed live to your screen. Ashbi will now show you exactly that."

---

### 4 · Ashbi — 🖥️ Live demo: slow-motion & race  *(≈2:30, demo)*
"Thanks Alan. Let me show you this running.

*(Slow-mo)* Here's the app. I'll type a target, choose **6 workers** and
**slow-motion** mode, and press Start. Watch — each box is a **separate CPU
process**, and each is trying a different part of the search space. You can see
the little combination-lock rolling through guesses, and each worker's slice
range underneath. I can drag this **speed slider live** to speed them up or slow
them down. This is the decomposition Farsan described — made visible.

*(Race)* Slow-motion is for *seeing* it. Now let me switch to **Race mode**,
which runs the workers at **full speed**. … And there — one worker found the
password, the rest stopped instantly thanks to that shared 'found' flag, and it
even timed a single-core run for comparison.

The takeaway: six real processes, searching different slices at the same time,
cooperating to stop the moment one wins. Tom Geo will now show how this works
with *real* password hashes and a dictionary attack."

---

### 5 · Tom Geo — 🖥️ Hashing & dictionary attack  *(≈2:30, demo)*
"Thanks Ashbi. So far we compared guesses directly — but real systems never
store your password. They store its **hash**, a one-way fingerprint. A real
cracker only has that hash.

Our app does it properly: it hashes the target once — here with **SHA-256** — and
hides the plaintext. You can see the hash right here. Each worker now **hashes
every guess** and compares. A match means we've recovered the password. Hashing
is also real CPU work, which matters for the speed measurements coming next.

*(Dictionary)* There's also a smarter strategy than brute force: a **dictionary
attack**. Instead of generating every combination, we try a **wordlist** of
common passwords. Let me switch Attack to **Dictionary** and run it. Notice the
boxes now show real words — and importantly, the wordlist is **split across the
workers**, each worker taking a chunk of the list. That's a *second*
decomposition strategy: brute-force splits a number range; dictionary splits a
list. Same parallel idea, different problem shape.

Joshua will now show how we *measure* the speedup and what it tells us."

---

### 6 · Joshua — 🖥️ Scaling study, results & conclusion  *(≈2:30, demo, end)*
"Thanks Tom. The big question in parallel computing is: **how much faster is it,
really?** Let me run the **Scaling study**.

*(Click Scaling study, wait a few seconds)* This runs the *same* workload with
1, 2, 4, 8, and 12 workers and times each. Here's the result. The blue line is
our **measured speedup**; the grey dashed line is the **ideal** (perfect
doubling); and the orange line is **Amdahl's law**.

Two things to notice. One — adding cores really does speed us up: from 1× up to
nearly **5× on 12 cores**. Two — it's **not** 12×, and efficiency drops as we
add workers. That's **Amdahl's law**: every program has a small **serial part** —
starting processes, passing messages — that can't be parallelised. Here it's
about 13%, which caps the speedup at roughly **7×** no matter how many cores we
add.

So, to conclude: we built a true multiprocessing password cracker that
**divides** the work across cores, **coordinates** them, uses a **realistic
hashing** workload, and **measures** the result. The speedup curve is our proof
that it genuinely runs in parallel — because a speedup above 1× is impossible
unless multiple cores are working at once. Thank you all — and thanks to Farsan
on the recording. We're happy to take questions."

---

## 🖥️ Live-demo run-sheet (quick reference for whoever drives)

**Before the talk:** `python server.py`, open http://127.0.0.1:5000, keep it on
screen. Default charset is fine. Also **cue up Farsan's recording** to play after
Novelia's introduction.

| Demo | Settings | What to say / show | Why it works |
|------|----------|--------------------|--------------|
| **Slow-mo** (Ashbi) | target `cave`, 6 workers, Attack = brute-force, **slow-mo**, speed ~30 | Point at the rolling guesses + slice ranges; drag the speed slider | Shows decomposition; won't "find" (deep) — that's fine, it's to *watch* |
| **Race** (Ashbi) | target `cat1`, 6 workers, **race** | One worker goes green, others stop; speedup panel appears | `cat1` is found fast → clear winner + stop-flag |
| **Dictionary** (Tom Geo) | target `password`, Attack = **dictionary**, race or slow-mo | Boxes show real words; point at "words 0–703…" slices | `password` is in the wordlist → guaranteed hit |
| **Scaling study** (Joshua) | just click **📊 Scaling study** | Wait ~5 s; explain measured vs ideal vs Amdahl + the table | Uses a pre-warmed pool → clean, honest curve |

**Demo safety tips**
- Keep passwords **short (4–5 chars)** so the space stays small.
- In **slow-mo**, a deep password won't be found at a few guesses/second — present
  it as "watch the mechanism", then switch to **race** for the actual find.
- For a **guaranteed dictionary hit**, use a word that's in `wordlist.txt`
  (`password`, `admin`, `cat1`, `qwerty`, `iloveyou`).
- If the race speedup looks *below* 1×, that's expected for an instant find
  (starting processes costs more than the tiny search) — the **Scaling study** is
  the real speedup demonstration.
