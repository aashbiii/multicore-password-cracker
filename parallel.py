"""
parallel.py
===========
Multiprocessing version of the password cracker.

Why multiprocessing and not threading?
    CPython's Global Interpreter Lock (GIL) means pure-Python CPU-bound work
    does not actually run in parallel across threads. Brute-forcing is entirely
    CPU-bound, so threads would take turns on one core. `multiprocessing` gives
    each worker its own Python interpreter and its own core, so the work really
    does run at the same time.

Decomposition:
    The search space is the integer range 0 .. N**L - 1 (see engine.py). We cut
    that range into W equal contiguous slices (engine.compute_slices) and hand
    one slice to each of W worker processes. Coverage is complete and the load
    is balanced.

Coordination:
    * A shared multiprocessing.Event ("found") is the stop flag. Whichever
      worker matches first sets it; the others notice on their next check and
      bail out early.
    * A multiprocessing.Queue carries progress and result messages back to the
      parent (the GUI or the CLI below).

Can be run directly for a quick check:

    python parallel.py password
    python parallel.py pass4 --workers 8
"""

import argparse
import multiprocessing as mp
import queue as _queue
import time

import engine


def worker(worker_id, target, charset, length, start, end,
           found_event, result_queue, progress_queue,
           report_every=engine.REPORT_EVERY):
    """Run in a child process: search one index slice [start, end).

    Reports progress through `progress_queue` while running, then puts a final
    summary on `result_queue` so the parent knows this worker has finished.
    """
    t0 = time.perf_counter()
    match, checked = engine.search_range(
        target, charset, length, start, end,
        found_event=found_event,
        progress_queue=progress_queue,
        worker_id=worker_id,
        report_every=report_every,
    )
    elapsed = time.perf_counter() - t0
    result_queue.put({
        "worker_id": worker_id,
        "match": match,
        "checked": checked,
        "elapsed": elapsed,
        "start": start,
        "end": end,
    })


def spawn_workers(target, charset, length, num_workers,
                  found_event, result_queue, progress_queue):
    """Create and start `num_workers` processes over equal index slices.

    Returns (processes, slices). The caller is responsible for joining /
    terminating the processes. Used by the GUI so it can poll without blocking.
    """
    total = engine.total_space(charset, length)
    slices = engine.compute_slices(total, num_workers)

    processes = []
    for worker_id, (start, end) in enumerate(slices):
        p = mp.Process(
            target=worker,
            args=(worker_id, target, charset, length, start, end,
                  found_event, result_queue, progress_queue),
            daemon=True,
        )
        processes.append(p)

    for p in processes:
        p.start()

    return processes, slices


def crack_parallel(target, charset, length, num_workers=None):
    """Blocking helper: run the parallel search and wait for it to finish.

    Returns (password_or_None, total_combinations_checked, elapsed_seconds,
             winning_worker_id_or_None).
    Used by the CLI below; the GUI uses spawn_workers directly so it can stay
    responsive.
    """
    if num_workers is None:
        num_workers = mp.cpu_count()

    found_event = mp.Event()
    result_queue = mp.Queue()
    progress_queue = mp.Queue()

    t0 = time.perf_counter()
    processes, _slices = spawn_workers(
        target, charset, length, num_workers,
        found_event, result_queue, progress_queue,
    )

    # Collect one final summary per worker. We MUST keep draining
    # progress_queue while we wait: a worker that has buffered progress
    # messages cannot exit until that buffer is flushed into the pipe, and the
    # pipe only drains if someone reads it. Reading progress here as we go
    # avoids a deadlock where join() hangs on an unread, full progress pipe.
    results = []
    while len(results) < len(processes):
        try:
            while True:
                progress_queue.get_nowait()
        except _queue.Empty:
            pass
        try:
            results.append(result_queue.get(timeout=0.05))
        except _queue.Empty:
            pass

    for p in processes:
        p.join()
    elapsed = time.perf_counter() - t0

    # Drain any remaining progress messages (keeps the queue tidy).
    try:
        while True:
            progress_queue.get_nowait()
    except _queue.Empty:
        pass

    total_checked = sum(r["checked"] for r in results)
    winner = next((r for r in results if r["match"] is not None), None)
    match = winner["match"] if winner else None
    winning_id = winner["worker_id"] if winner else None
    return match, total_checked, elapsed, winning_id


def _main():
    parser = argparse.ArgumentParser(description="Parallel password cracker (demo).")
    parser.add_argument("target", help="the password to brute-force (typed locally).")
    parser.add_argument("--charset", default=engine.DEFAULT_CHARSET,
                        help="characters to search over.")
    parser.add_argument("--workers", type=int, default=mp.cpu_count(),
                        help="number of worker processes (default: all cores).")
    args = parser.parse_args()

    missing = engine.validate_target(args.target, args.charset)
    if missing:
        parser.error("target contains characters not in the charset: "
                     + "".join(missing))

    length = len(args.target)
    total = engine.total_space(args.charset, length)
    print(f"Charset size : {len(args.charset)}")
    print(f"Length       : {length}")
    print(f"Search space : {total:,} candidates")
    print(f"Workers      : {args.workers}")
    print("Searching in parallel...")

    match, checked, elapsed, winner = crack_parallel(
        args.target, args.charset, length, args.workers
    )

    print(f"\nResult       : {match!r}")
    print(f"Found by     : worker {winner}" if winner is not None else "Found by     : -")
    print(f"Checked      : {checked:,} combinations (across all workers)")
    print(f"Elapsed      : {elapsed:.3f} s")


if __name__ == "__main__":
    # Required on Windows/macOS (spawn start method) so children don't re-run this.
    mp.freeze_support()
    _main()
