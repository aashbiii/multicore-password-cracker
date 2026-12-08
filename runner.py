"""
runner.py
=========
Real-multiprocessing engine for the WEB app, with two modes:

    * "slow"  — workers are throttled to a live-adjustable rate (candidates
                per second) and emit *every* candidate they try, so the browser
                can animate each guess (the slow-motion view).
    * "race"  — workers run at full native speed and emit only periodic
                progress, so you still get the real parallel wall-clock time
                for a truthful speedup number.

Both modes use genuine `multiprocessing` worker processes over equal,
contiguous index slices of the base-N search space (see engine.py). The GIL is
sidestepped because each worker is its own interpreter/process.

This module is deliberately kept free of any Flask / web imports so that the
child processes spawned on Windows/macOS (spawn start method) stay cheap and
don't drag the web server into every worker.
"""

import multiprocessing as mp
import time

import engine

# Slow-mo emits one message per candidate; cap the rate so SSE stays sane.
MAX_SLOW_RATE = 60.0        # candidates / second / worker
RACE_EMIT_INTERVAL = 0.04   # seconds between progress emits in race mode
RACE_STOP_CHECK = 4096      # how often race workers check the stop flag


def visual_worker(worker_id, target_hash, charset, length, start, end,
                  found_event, queue, speed_value, mode, algo):
    """Search index slice [start, end) and stream progress to `queue`.

    This is a realistic cracker: it only has `target_hash` (the hash of the
    secret), so it hashes each candidate and compares digests. When a worker's
    hash matches, it has recovered the plaintext candidate.

    Messages are plain dicts:
        {"id", "candidate", "checked", "status"}
    status is one of: "run" (still searching), "found", "stopped", "done".
    Each worker emits many "run" messages then exactly one terminal message.
    """
    checked = 0
    last_emit = 0.0

    for index in range(start, end):
        candidate = engine.index_to_candidate(index, charset, length)
        checked += 1

        # --- the actual "crack" test: hash the guess, compare digests -----
        if engine.hash_text(candidate, algo) == target_hash:
            found_event.set()
            queue.put({"id": worker_id, "candidate": candidate,
                       "checked": checked, "status": "found"})
            return

        now = time.perf_counter()

        if mode == "slow":
            # Show every single guess, paced to the (live) target rate.
            queue.put({"id": worker_id, "candidate": candidate,
                       "checked": checked, "status": "run"})
            if found_event.is_set():
                queue.put({"id": worker_id, "candidate": candidate,
                           "checked": checked, "status": "stopped"})
                return
            rate = speed_value.value
            if rate < 0.5:
                rate = 0.5
            elif rate > MAX_SLOW_RATE:
                rate = MAX_SLOW_RATE
            time.sleep(1.0 / rate)
        else:
            # Full speed: emit a sampled candidate at most every ~40 ms.
            if now - last_emit >= RACE_EMIT_INTERVAL:
                queue.put({"id": worker_id, "candidate": candidate,
                           "checked": checked, "status": "run"})
                last_emit = now
                if found_event.is_set():
                    queue.put({"id": worker_id, "candidate": candidate,
                               "checked": checked, "status": "stopped"})
                    return
            elif checked % RACE_STOP_CHECK == 0 and found_event.is_set():
                queue.put({"id": worker_id, "candidate": candidate,
                           "checked": checked, "status": "stopped"})
                return

    # Scanned the whole slice without matching.
    queue.put({"id": worker_id, "candidate": None,
               "checked": checked, "status": "done"})


def dict_worker(worker_id, target_hash, words, found_event, queue,
                speed_value, mode, algo):
    """Dictionary attack: hash each word in this worker's slice `words`.

    Same streaming/pacing behaviour as visual_worker, but the "candidate" is a
    dictionary word rather than a generated base-N string. This demonstrates a
    *list partitioning* decomposition (split the wordlist) as opposed to the
    *index-range partitioning* of the brute-force attack.
    """
    checked = 0
    last_emit = 0.0

    for word in words:
        checked += 1

        if engine.hash_text(word, algo) == target_hash:
            found_event.set()
            queue.put({"id": worker_id, "candidate": word,
                       "checked": checked, "status": "found"})
            return

        now = time.perf_counter()
        if mode == "slow":
            queue.put({"id": worker_id, "candidate": word,
                       "checked": checked, "status": "run"})
            if found_event.is_set():
                queue.put({"id": worker_id, "candidate": word,
                           "checked": checked, "status": "stopped"})
                return
            rate = speed_value.value
            if rate < 0.5:
                rate = 0.5
            elif rate > MAX_SLOW_RATE:
                rate = MAX_SLOW_RATE
            time.sleep(1.0 / rate)
        else:
            if now - last_emit >= RACE_EMIT_INTERVAL:
                queue.put({"id": worker_id, "candidate": word,
                           "checked": checked, "status": "run"})
                last_emit = now
                if found_event.is_set():
                    queue.put({"id": worker_id, "candidate": word,
                               "checked": checked, "status": "stopped"})
                    return
            elif checked % RACE_STOP_CHECK == 0 and found_event.is_set():
                queue.put({"id": worker_id, "candidate": word,
                           "checked": checked, "status": "stopped"})
                return

    queue.put({"id": worker_id, "candidate": None,
               "checked": checked, "status": "done"})


class Run:
    """One cracking run: owns its worker processes, queue and shared flags."""

    _next_id = 1

    def __init__(self, target_hash, charset, length, workers, mode, speed, algo,
                 attack="brute", words=None):
        self.id = Run._next_id
        Run._next_id += 1

        self.target_hash = target_hash
        self.algo = algo
        self.charset = charset
        self.length = length
        self.workers = workers
        self.mode = mode
        self.attack = attack

        self.found = mp.Event()
        self.queue = mp.Queue()
        self.speed = mp.Value("d", float(speed))
        self.start_time = time.perf_counter()
        self.procs = []

        if attack == "dict":
            # List partitioning: cut the wordlist into contiguous slices.
            self.words = words or []
            self.total = len(self.words)
            self.slices = engine.compute_slices(self.total, workers)
            for wid, (s, e) in enumerate(self.slices):
                p = mp.Process(
                    target=dict_worker,
                    args=(wid, target_hash, self.words[s:e],
                          self.found, self.queue, self.speed, mode, algo),
                    daemon=True,
                )
                self.procs.append(p)
        else:
            # Index-range partitioning over the base-N brute-force space.
            self.total = engine.total_space(charset, length)
            self.slices = engine.compute_slices(self.total, workers)
            for wid, (s, e) in enumerate(self.slices):
                p = mp.Process(
                    target=visual_worker,
                    args=(wid, target_hash, charset, length, s, e,
                          self.found, self.queue, self.speed, mode, algo),
                    daemon=True,
                )
                self.procs.append(p)

        for p in self.procs:
            p.start()

    def set_speed(self, value):
        self.speed.value = float(value)

    def terminate(self):
        """Signal stop and tear down all workers."""
        self.found.set()
        for p in self.procs:
            if p.is_alive():
                p.terminate()
            p.join(timeout=1)
        self.procs = []


# ===========================================================================
# Scaling study
# ---------------------------------------------------------------------------
# To measure parallel scaling honestly we do NOT time a first-match search
# (that depends on where the match happens to be and is noisy). Instead we do
# a fixed amount of work — hash a fixed number of candidates — and time how
# that fixed work speeds up as we add worker processes. That is a clean
# "strong scaling" experiment: fixed problem size, varying core count.
# ===========================================================================

SCALE_WORK = 1_200_000     # candidates hashed per sweep (fixed problem size)


def _noop(x):
    """Trivial task used to warm up (fully start) the pool before timing."""
    return x


def scan_chunk(args):
    """Hash every candidate in one index slice — pure CPU work, result ignored."""
    start, end, charset, length, algo = args
    for index in range(start, end):
        candidate = engine.index_to_candidate(index, charset, length)
        engine.hash_text(candidate, algo)
    return end - start


def run_scaling(charset, length, algo, worker_counts, scale_work=SCALE_WORK):
    """Time a fixed hashing workload across each worker count.

    Uses a single process Pool created *before* timing, so the measured times
    reflect compute scaling rather than one-off process-startup cost (which on
    Windows includes re-importing the module in every child). For a given
    worker count W we hand the pool exactly W equal chunks, so only W workers
    are busy and the wall time reflects W-way parallelism.

    Returns (results, work) where results is a list of dicts
    {"workers", "time", "speedup", "efficiency"} measured against 1 worker.
    """
    total = engine.total_space(charset, length)
    work = min(scale_work, total)
    max_workers = max(worker_counts)

    raw = []
    with mp.Pool(processes=max_workers) as pool:
        # Warm up: force every pool worker to spin up and import before timing.
        pool.map(_noop, range(max_workers))

        for w in worker_counts:
            slices = engine.compute_slices(work, w)
            tasks = [(s, e, charset, length, algo) for (s, e) in slices]
            t0 = time.perf_counter()
            pool.map(scan_chunk, tasks, chunksize=1)
            elapsed = time.perf_counter() - t0
            raw.append({"workers": w, "time": elapsed})

    base = raw[0]["time"]        # worker_counts[0] is the 1-worker baseline
    results = []
    for r in raw:
        speedup = base / r["time"] if r["time"] > 0 else 0.0
        results.append({
            "workers": r["workers"],
            "time": r["time"],
            "speedup": speedup,
            "efficiency": speedup / r["workers"],
        })
    return results, work


class RunManager:
    """Holds the single active run (one demo at a time) and supersedes it."""

    def __init__(self):
        self.current = None

    def start(self, target_hash, charset, length, workers, mode, speed, algo,
              attack="brute", words=None):
        self.stop()
        self.current = Run(target_hash, charset, length, workers, mode, speed,
                           algo, attack=attack, words=words)
        return self.current

    def set_speed(self, value):
        if self.current:
            self.current.set_speed(value)

    def stop(self):
        if self.current:
            self.current.terminate()
            self.current = None
