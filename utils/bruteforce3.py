#!/usr/bin/env python3
"""Brute-force search for 3-byte Jelly programs producing a given output.

Usage:
    python utils/bruteforce3.py

Tries all 256^3 programs and prints any that produce TARGET with no inputs.
Kills workers that run for more than TIMEOUT seconds to handle infinite loops.
"""

import multiprocessing as mp
import time
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from jelly.interpreter import code_page

TARGET = [1, 0, 0, 0, 1]
TIMEOUT = 0.1
N_WORKERS = 12
ALPHABET = [c for c in code_page if c.isascii() and c.isalnum()]


def _worker(in_q, out_q):
    import os
    from jelly import jelly_eval
    # Suppress any stdout/stderr output from jelly programs
    devnull = os.open(os.devnull, os.O_WRONLY)
    os.dup2(devnull, 1)
    os.dup2(devnull, 2)
    os.close(devnull)
    while True:
        code = in_q.get()
        if code is None:
            break
        try:
            result = jelly_eval(code, [])
            out_q.put((code, result == TARGET))
        except Exception:
            out_q.put((code, False))


def main():
    n = len(ALPHABET)
    total = n ** 3
    print(f"Searching {total:,} programs ({n}-char alphabet) on {N_WORKERS} workers...", flush=True)

    out_q = mp.Queue()

    # slots[i] = [process, in_queue, start_time | None, current_code | None]
    slots = []
    for _ in range(N_WORKERS):
        q = mp.SimpleQueue()
        p = mp.Process(target=_worker, args=(q, out_q), daemon=True)
        p.start()
        slots.append([p, q, None, None])

    def restart_slot(i):
        p, q, _, _ = slots[i]
        p.kill()
        p.join()
        nq = mp.SimpleQueue()
        np_ = mp.Process(target=_worker, args=(nq, out_q), daemon=True)
        np_.start()
        slots[i] = [np_, nq, None, None]

    programs = (
        ALPHABET[a] + ALPHABET[b] + ALPHABET[c]
        for a in range(n) for b in range(n) for c in range(n)
    )

    found = []
    submitted = 0
    # pending: codes currently assigned to a worker slot
    pending = set()
    exhausted = False
    t_start = time.monotonic()

    try:
        while not exhausted or pending:
            # 1. Fill idle slots
            for i, slot in enumerate(slots):
                if slot[2] is None and not exhausted:
                    code = next(programs, None)
                    if code is None:
                        exhausted = True
                        break
                    slot[1].put(code)
                    slot[2] = time.monotonic()
                    slot[3] = code
                    pending.add(code)
                    submitted += 1
                    if submitted % 10_000 == 0:
                        pct = 100.0 * submitted / total
                        print(
                            f"  {submitted:,}/{total:,} ({pct:.1f}%)  found: {found}",
                            flush=True,
                        )

            # 2. Reap timed-out workers
            now = time.monotonic()
            for i, slot in enumerate(slots):
                if slot[2] is not None and now - slot[2] > TIMEOUT:
                    pending.discard(slot[3])
                    restart_slot(i)

            # 3. Drain completed results
            while True:
                try:
                    code, match = out_q.get_nowait()
                except Exception:
                    break
                if code not in pending:
                    # Stale result from a worker that was killed — ignore
                    continue
                pending.discard(code)
                if match:
                    found.append(code)
                    print(f"  FOUND: {repr(code)}", flush=True)
                # Clear the slot so it can accept new work
                for slot in slots:
                    if slot[3] == code:
                        slot[2] = None
                        slot[3] = None
                        break

            time.sleep(0.0005)

    finally:
        for p, q, _, _ in slots:
            p.kill()

    elapsed = time.monotonic() - t_start
    print(f"\nDone in {elapsed:.1f}s. {submitted:,} submitted, {len(found)} match(es).")
    print(f"Matches: {found}")


if __name__ == "__main__":
    mp.set_start_method("fork")
    main()
