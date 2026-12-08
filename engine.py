"""
engine.py
=========
Shared brute-force logic for the Multi-Core Password Cracker demo.

This module contains everything that both the sequential and the parallel
runners need, so the search behaviour is identical and only the *orchestration*
(one process vs. many) differs.

Key idea — the "indexed search space":
    Every candidate password is treated as a number written in base-N, where
    N = len(charset). With a password of length L there are exactly N ** L
    possible candidates, indexed 0 .. (N ** L - 1).

    index_to_candidate() turns an index into its string, and
    candidate_to_index() turns a string back into its index.

Because the whole space is just a contiguous range of integers, splitting the
work across workers is simply splitting that integer range into equal slices.
We never split by "first letter" (A-F, G-L, ...) — that under-covers the space
and unbalances the load. Equal contiguous index slices give complete coverage
and balanced work.
"""

import hashlib
import string

# ---------------------------------------------------------------------------
# Default charset: lowercase letters + digits + a handful of common symbols.
# Configurable from the GUI. Keep it modest so the demo runs quickly.
# ---------------------------------------------------------------------------
DEFAULT_CHARSET = string.ascii_lowercase + string.digits + "!@#_-"

# How many candidates a worker checks between progress reports / stop checks.
# Small enough that progress bars move and early-stop is responsive, large
# enough that we don't flood the queue.
REPORT_EVERY = 2000

# Hash algorithms the cracker can target. A real cracker never sees the
# plaintext — it only has the hash — so each guess must be hashed and compared.
# This also makes the per-candidate cost real CPU work (good for scaling).
HASH_ALGOS = ("md5", "sha1", "sha256")
DEFAULT_ALGO = "sha256"


def hash_text(text, algo=DEFAULT_ALGO):
    """Return the hex digest of `text` under the given hash algorithm."""
    return hashlib.new(algo, text.encode("utf-8")).hexdigest()


def total_space(charset, length):
    """Return N ** L, the total number of candidates for this charset/length."""
    return len(charset) ** length


def index_to_candidate(index, charset, length):
    """Convert an integer index into its fixed-length candidate string.

    Treats `index` as a base-N number (N = len(charset)) with `length` digits.
    index 0            -> charset[0]  repeated `length` times
    index N**length-1  -> charset[-1] repeated `length` times
    """
    n = len(charset)
    chars = []
    for _ in range(length):
        index, remainder = divmod(index, n)
        chars.append(charset[remainder])
    # We built the string from least-significant "digit" first, so reverse it.
    return "".join(reversed(chars))


def candidate_to_index(candidate, charset):
    """Convert a candidate string back into its integer index (inverse above)."""
    n = len(charset)
    index = 0
    for ch in candidate:
        index = index * n + charset.index(ch)
    return index


def compute_slices(total, num_workers):
    """Split range(0, total) into `num_workers` equal contiguous slices.

    Returns a list of (start, end) tuples (end exclusive). Any remainder is
    spread one-per-worker across the first workers so slice sizes differ by at
    most one — complete coverage, balanced load.
    """
    base, remainder = divmod(total, num_workers)
    slices = []
    start = 0
    for i in range(num_workers):
        size = base + (1 if i < remainder else 0)
        slices.append((start, start + size))
        start += size
    return slices


def validate_target(target, charset):
    """Return a list of characters in `target` that are not in `charset`.

    An empty list means the target is reachable with the given charset.
    """
    return sorted({ch for ch in target if ch not in charset})


def search_words(words, target_hash, algo=DEFAULT_ALGO):
    """Sequentially hash each word in `words`, comparing to `target_hash`.

    Used as the single-process baseline for a dictionary attack (the parallel
    version splits `words` into contiguous slices across workers).
    Returns (match_or_None, number_of_words_checked).
    """
    checked = 0
    for word in words:
        checked += 1
        if hash_text(word, algo) == target_hash:
            return word, checked
    return None, checked


def search_range(target, charset, length, start, end,
                 found_event=None, progress_queue=None,
                 worker_id=0, report_every=REPORT_EVERY,
                 target_hash=None, algo=None):
    """Iterate index range [start, end) looking for the target.

    This is the single search loop shared by both runners. It works in two
    modes:
      * plaintext  (algo is None) — compare the candidate to `target` directly.
      * hash        (algo given)  — hash each candidate and compare the digest
                                    to `target_hash` (the realistic cracker).

    Parameters
    ----------
    target        : the password string we are trying to reproduce.
    charset       : the alphabet of allowed characters.
    length        : password length (number of base-N digits).
    start, end    : the half-open index slice this call is responsible for.
    found_event   : optional multiprocessing.Event. If set by another worker,
                    this call stops early. This call sets it when it wins.
    progress_queue: optional multiprocessing.Queue for progress/result messages.
    worker_id     : identifies this worker in progress messages (-1 = sequential).
    report_every  : how often (in candidates) to report progress / check stop.

    Returns (match_or_None, number_of_candidates_checked).

    Progress messages pushed onto the queue are plain dicts:
        {'worker_id', 'checked', 'status', 'match'}
    where status is one of: 'searching', 'found', 'stopped', 'exhausted'.
    """
    checked = 0
    for index in range(start, end):
        candidate = index_to_candidate(index, charset, length)
        checked += 1

        hit = (hash_text(candidate, algo) == target_hash) if algo \
            else (candidate == target)
        if hit:
            # We found it. Signal everyone else to stop and report the win.
            if found_event is not None:
                found_event.set()
            if progress_queue is not None:
                progress_queue.put({
                    "worker_id": worker_id,
                    "checked": checked,
                    "status": "found",
                    "match": candidate,
                })
            return candidate, checked

        # Periodically: check whether someone else already won, and report progress.
        if checked % report_every == 0:
            if found_event is not None and found_event.is_set():
                if progress_queue is not None:
                    progress_queue.put({
                        "worker_id": worker_id,
                        "checked": checked,
                        "status": "stopped",
                        "match": None,
                    })
                return None, checked
            if progress_queue is not None:
                progress_queue.put({
                    "worker_id": worker_id,
                    "checked": checked,
                    "status": "searching",
                    "match": None,
                })

    # Searched our whole slice without finding the target.
    if progress_queue is not None:
        progress_queue.put({
            "worker_id": worker_id,
            "checked": checked,
            "status": "exhausted",
            "match": None,
        })
    return None, checked
