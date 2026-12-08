"""
benchmark.py
============
Runs the sequential and parallel crackers over several target passwords and
prints a comparison table (sequential time, parallel time, speedup). Handy for
the project report: it gives repeatable numbers instead of eyeballing the GUI.

Usage:
    python benchmark.py
    python benchmark.py --workers 8 --repeat 3 cat1 zz9 m4x!

Notes:
    * Each password is timed `--repeat` times and the *best* (fastest) run is
      reported, which reduces noise from OS scheduling and process startup.
    * Speedup = sequential_time / parallel_time. On tiny spaces the parallel
      run can be slower than sequential because process-spawn overhead
      dominates — that contrast is itself worth showing in the report.
"""

import argparse
import multiprocessing as mp

import engine
import sequential
import parallel

# Default demo targets: a fast early win, a late win, and a mixed-charset one.
DEFAULT_TARGETS = ["cat1", "zz9", "m4x!"]


def time_sequential(target, charset, repeat):
    """Return (match, checked, best_elapsed) over `repeat` sequential runs."""
    length = len(target)
    best = None
    match = checked = None
    for _ in range(repeat):
        m, c, elapsed = sequential.crack_sequential(target, charset, length)
        if best is None or elapsed < best:
            best, match, checked = elapsed, m, c
    return match, checked, best


def time_parallel(target, charset, workers, repeat):
    """Return (match, checked, best_elapsed, winner) over `repeat` parallel runs."""
    length = len(target)
    best = None
    match = checked = winner = None
    for _ in range(repeat):
        m, c, elapsed, w = parallel.crack_parallel(target, charset, length, workers)
        if best is None or elapsed < best:
            best, match, checked, winner = elapsed, m, c, w
    return match, checked, best, winner


def run(targets, charset, workers, repeat):
    print(f"Charset size : {len(charset)}")
    print(f"Workers      : {workers}")
    print(f"Repeat       : {repeat} (reporting the fastest run of each)\n")

    header = f"{'password':<12}{'len':>4}{'space':>14}{'seq (s)':>12}{'par (s)':>12}{'speedup':>10}{'winner':>8}"
    print(header)
    print("-" * len(header))

    for target in targets:
        missing = engine.validate_target(target, charset)
        if missing:
            print(f"{target:<12}  SKIPPED — chars not in charset: {''.join(missing)}")
            continue

        length = len(target)
        space = engine.total_space(charset, length)

        _, _, seq_t = time_sequential(target, charset, repeat)
        _, _, par_t, winner = time_parallel(target, charset, workers, repeat)
        speedup = seq_t / par_t if par_t else float("inf")

        print(f"{target:<12}{length:>4}{space:>14,}{seq_t:>12.3f}{par_t:>12.3f}"
              f"{speedup:>9.2f}x{winner:>8}")


def _main():
    parser = argparse.ArgumentParser(description="Benchmark sequential vs parallel cracking.")
    parser.add_argument("targets", nargs="*", default=DEFAULT_TARGETS,
                        help=f"passwords to test (default: {' '.join(DEFAULT_TARGETS)}).")
    parser.add_argument("--charset", default=engine.DEFAULT_CHARSET,
                        help="characters to search over.")
    parser.add_argument("--workers", type=int, default=mp.cpu_count(),
                        help="number of worker processes (default: all cores).")
    parser.add_argument("--repeat", type=int, default=3,
                        help="runs per password; fastest is reported (default: 3).")
    args = parser.parse_args()

    targets = args.targets if args.targets else DEFAULT_TARGETS
    run(targets, args.charset, args.workers, args.repeat)


if __name__ == "__main__":
    mp.freeze_support()
    _main()
