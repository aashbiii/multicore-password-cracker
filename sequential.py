"""
sequential.py
=============
Single-process baseline for the password cracker.

One process walks the *entire* index range (0 .. N**L - 1) in order until it
finds the target. This is the "slow" baseline we compare the parallel version
against to measure speedup.

Can be run directly from the command line for a quick check:

    python sequential.py password
    python sequential.py pass4 --charset abcdefghijklmnopqrstuvwxyz
"""

import argparse
import time

import engine


def crack_sequential(target, charset, length,
                     progress_queue=None, report_every=engine.REPORT_EVERY):
    """Search the whole space in a single thread of execution.

    Returns (password_or_None, combinations_checked, elapsed_seconds).
    """
    start_time = time.perf_counter()
    match, checked = engine.search_range(
        target, charset, length,
        start=0,
        end=engine.total_space(charset, length),
        found_event=None,            # no early-stop: there is only one worker
        progress_queue=progress_queue,
        worker_id=-1,                # -1 marks the sequential run in messages
        report_every=report_every,
    )
    elapsed = time.perf_counter() - start_time
    return match, checked, elapsed


def sequential_process(target, charset, length, result_queue, progress_queue):
    """Entry point when the GUI runs the sequential search in its own process.

    Running it in a separate process keeps the Tkinter main thread free and
    makes the timing measurement comparable to the parallel run.
    """
    match, checked, elapsed = crack_sequential(
        target, charset, length, progress_queue=progress_queue
    )
    result_queue.put({
        "match": match,
        "checked": checked,
        "elapsed": elapsed,
    })


def _main():
    parser = argparse.ArgumentParser(description="Sequential password cracker (demo).")
    parser.add_argument("target", help="the password to brute-force (typed locally).")
    parser.add_argument("--charset", default=engine.DEFAULT_CHARSET,
                        help="characters to search over.")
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
    print("Searching sequentially...")

    match, checked, elapsed = crack_sequential(args.target, args.charset, length)

    print(f"\nResult       : {match!r}")
    print(f"Checked      : {checked:,} combinations")
    print(f"Elapsed      : {elapsed:.3f} s")


if __name__ == "__main__":
    _main()
