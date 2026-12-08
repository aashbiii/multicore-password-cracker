"""
server.py
=========
Flask backend + main entry point for the web version of the Multi-Core
Password Cracker.

Endpoints
---------
GET  /                      -> the single-page UI
GET  /stream?...            -> Server-Sent Events: starts a run and streams it
POST /speed  {value}        -> live-adjust the slow-mo rate (candidates/sec)
POST /stop                  -> stop the current run

The /stream endpoint both *starts* a run (real multiprocessing workers over
equal index slices) and streams its progress to the browser as SSE. In "race"
mode it also times a full-speed sequential baseline afterwards so the UI can
show a truthful sequential-vs-parallel speedup.

Run it:
    python server.py
then open http://127.0.0.1:5000
"""

import json
import multiprocessing as mp
import os
import queue as _queue
import time

from flask import Flask, Response, request, render_template, jsonify

import engine
import runner

app = Flask(__name__)
manager = runner.RunManager()

# Safety rails for an in-browser teaching demo.
MAX_WORKERS = 32
MAX_SPACE = 150_000_000


def _load_wordlist():
    """Load the bundled dictionary (one word per line) once at startup."""
    path = os.path.join(os.path.dirname(__file__), "wordlist.txt")
    try:
        with open(path, encoding="utf-8") as f:
            seen, words = set(), []
            for line in f:
                w = line.strip()
                if w and w not in seen:
                    seen.add(w)
                    words.append(w)
            return words
    except OSError:
        return []


WORDLIST = _load_wordlist()


def _sse(event, data):
    """Format one Server-Sent Event frame."""
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/stream")
def stream():
    # --- parse + validate parameters --------------------------------------
    target = request.args.get("target", "")
    charset = request.args.get("charset", engine.DEFAULT_CHARSET)
    mode = request.args.get("mode", "slow")
    algo = request.args.get("algo", engine.DEFAULT_ALGO)
    attack = request.args.get("attack", "brute")
    try:
        workers = int(request.args.get("workers", 4))
        speed = float(request.args.get("speed", 8))
    except ValueError:
        return "bad parameters", 400
    if algo not in engine.HASH_ALGOS:
        algo = engine.DEFAULT_ALGO
    if attack not in ("brute", "dict"):
        attack = "brute"

    def error_stream(message):
        return Response(_sse("error", {"message": message}),
                        mimetype="text/event-stream")

    if not target:
        return error_stream("Type a password to crack.")
    workers = max(1, min(MAX_WORKERS, workers))
    if mode not in ("slow", "race"):
        mode = "slow"

    # A real cracker only holds the hash of the secret, never the plaintext.
    length = len(target)
    target_hash = engine.hash_text(target, algo)

    if attack == "dict":
        if not WORDLIST:
            return error_stream("No wordlist is loaded on the server.")
        total = len(WORDLIST)
        run = manager.start(target_hash, charset, length, workers, mode, speed,
                            algo, attack="dict", words=WORDLIST)
    else:
        if len(set(charset)) < 2:
            return error_stream("Charset needs at least 2 distinct characters.")
        missing = engine.validate_target(target, charset)
        if missing:
            return error_stream("Characters not in charset: " + " ".join(missing))
        total = engine.total_space(charset, length)
        if total > MAX_SPACE:
            return error_stream(
                f"Search space {total:,} is too large for the demo "
                f"(limit {MAX_SPACE:,}). Use fewer characters or a shorter password.")
        run = manager.start(target_hash, charset, length, workers, mode, speed,
                            algo, attack="brute")

    def generate():
        # Tell the client the layout: one box per worker, each with its slice.
        yield _sse("init", {
            "runId": run.id,
            "mode": mode,
            "attack": attack,
            "workers": workers,
            "length": run.length,
            "charset": charset,
            "total": total,
            "algo": algo,
            "targetHash": target_hash,
            "slices": [{"start": s, "end": e, "size": e - s}
                       for (s, e) in run.slices],
        })

        finished = set()
        winner = None
        while len(finished) < workers:
            # Bail out if a newer run superseded this one.
            if manager.current is not run:
                return
            try:
                msg = run.queue.get(timeout=0.5)
            except _queue.Empty:
                yield ": keepalive\n\n"
                continue

            yield _sse("progress", msg)
            if msg["status"] in ("found", "done", "stopped"):
                finished.add(msg["id"])
                if msg["status"] == "found":
                    winner = msg["id"]

        par_time = time.perf_counter() - run.start_time
        total_checked = None  # aggregate is tracked client-side from messages

        if mode == "race":
            # Truthful speedup: time a single-process full-speed scan.
            yield _sse("baseline", {"status": "running"})
            t0 = time.perf_counter()
            if attack == "dict":
                match, checked = engine.search_words(WORDLIST, target_hash, algo)
            else:
                match, checked = engine.search_range(
                    None, charset, run.length, 0, total,
                    target_hash=target_hash, algo=algo)
            seq_time = time.perf_counter() - t0
            speedup = (seq_time / par_time) if par_time > 0 else None
            yield _sse("complete", {
                "winner": winner,
                "parTime": par_time,
                "seqTime": seq_time,
                "speedup": speedup,
                "seqChecked": checked,
            })
        else:
            yield _sse("complete", {"winner": winner, "parTime": par_time})

    return Response(generate(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache",
                             "X-Accel-Buffering": "no"})


@app.route("/speed", methods=["POST"])
def set_speed():
    data = request.get_json(silent=True) or {}
    try:
        value = float(data.get("value"))
    except (TypeError, ValueError):
        return jsonify({"ok": False}), 400
    manager.set_speed(value)
    return jsonify({"ok": True})


@app.route("/stop", methods=["POST"])
def stop():
    manager.stop()
    return jsonify({"ok": True})


def _worker_counts(max_workers):
    """Powers of two up to max_workers, always including 1 and max_workers."""
    counts = [1]
    w = 2
    while w < max_workers:
        counts.append(w)
        w *= 2
    if max_workers > 1:
        counts.append(max_workers)
    return sorted(set(counts))


def _amdahl_serial_fraction(results):
    """Estimate the serial fraction f from the highest-worker speedup.

    Amdahl's law: S(P) = 1 / (f + (1 - f)/P). Solving for f given a measured
    S at P:  f = (P/S - 1) / (P - 1).
    """
    top = results[-1]
    P, S = top["workers"], top["speedup"]
    if P <= 1 or S <= 0:
        return 0.0
    f = (P / S - 1.0) / (P - 1.0)
    return max(0.0, min(1.0, f))


@app.route("/scaling")
def scaling():
    """Run a strong-scaling study and return speedup/efficiency vs. workers."""
    charset = request.args.get("charset", engine.DEFAULT_CHARSET)
    algo = request.args.get("algo", engine.DEFAULT_ALGO)
    if algo not in engine.HASH_ALGOS:
        algo = engine.DEFAULT_ALGO
    try:
        length = int(request.args.get("length", 4))
    except ValueError:
        length = 4
    length = max(1, min(8, length))
    if len(set(charset)) < 2:
        return jsonify({"ok": False, "error": "charset too small"}), 400

    cores = mp.cpu_count()
    try:
        max_workers = int(request.args.get("maxWorkers", cores))
    except ValueError:
        max_workers = cores
    max_workers = max(1, min(MAX_WORKERS, max_workers, cores))

    counts = _worker_counts(max_workers)
    results, work = runner.run_scaling(charset, length, algo, counts)
    serial_fraction = _amdahl_serial_fraction(results)

    return jsonify({
        "ok": True,
        "algo": algo,
        "length": length,
        "cores": cores,
        "work": work,
        "results": results,
        "serialFraction": serial_fraction,
    })


def main():
    import multiprocessing as mp
    import os
    mp.freeze_support()
    # Honor a PORT/HOST from the environment (e.g. a preview harness) and
    # fall back to the usual Flask defaults for a plain `python server.py`.
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "5000"))
    # use_reloader=False: the reloader + multiprocessing spawn don't mix well.
    app.run(host=host, port=port, threaded=True, use_reloader=False)


if __name__ == "__main__":
    main()
