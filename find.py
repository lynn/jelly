#!/usr/bin/env python3
"""Brute-force search over N-token parsed Jelly chains, bypassing the parser.

Token alphabet:
  - Integer literals 0..20
  - All single-char atoms (minus a banned set of slow/looping ones)

Uses SIGALRM for per-program timeouts (no process kill overhead) and batched
IPC to minimise queue round-trips. Both are PyPy3-compatible.
"""

import multiprocessing as mp
import signal
import time
import sys
import os
from itertools import product, islice

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from jelly.interpreter import atoms, create_literal, variadic_chain, monadic_chain, quicks, hypers
from jelly.utils import attrdict

INPUT = lambda: ()
TARGET = [2, 3, 5]
TIMEOUT = 0.01        # per-program time limit (seconds), enforced via SIGALRM
BATCH_SIZE = 20000    # programs per queue message
N_WORKERS = 20
N_TOKENS = int(sys.argv[2] if len(sys.argv) > 1 and sys.argv[1] == 'profile' else sys.argv[1]) if len(sys.argv) > 1 else 3

BANNED = set('Ɠƈɠ®VWX°ẸḲKỴYṆṾȦĊḞṄȮṘẊvḥḷṛȯȧ⁼⁻⁸⁹')
# Quicks that reference outmost_links (other chains) or have risky parse-time conditions
QUICK_BANNED = {'ß', '¢', 'Ç', 'ç', 'Ñ', 'ñ', 'ƭ', '¡', 'Ƭ', '¿'}
# Hypers that reference outmost_links (links param)
HYPER_BANNED = set('£Ŀŀ')

# 3-tuples: (display_char, kind, data)
#   kind='atom'  -> data is the atom attrdict
#   kind='quick' -> data is the quick attrdict (has .condition and .quicklink)
#   kind='hyper' -> data is the hyper callable (link, links) -> attrdict
TOKENS = (
    [(str(n), 'atom', create_literal(str(n))) for n in range(10)] +
    [('.', 'atom', create_literal('.'))] +
    [(c, 'atom', atom) for c, atom in atoms.items() if len(c) == 1 and c not in BANNED] +
    [(c, 'quick', q) for c, q in quicks.items() if len(c) == 1 and c not in QUICK_BANNED] +
    [(c, 'hyper', h) for c, h in hypers.items() if len(c) == 1 and c not in HYPER_BANNED]
)

import random
random.shuffle(TOKENS)

# Generous slot timeout: give the worker time to finish the whole batch
SLOT_TIMEOUT = BATCH_SIZE * TIMEOUT + 10


def _alarm(signum, frame):
    raise TimeoutError()


def _worker(in_q, out_q):
    import resource
    import copy

    devnull = os.open(os.devnull, os.O_WRONLY)
    os.dup2(devnull, 1); os.dup2(devnull, 2)
    os.close(devnull)

    # Cap virtual address space at current usage + 200 MB so runaway
    # allocations raise MemoryError rather than swelling to gigabytes.
    _cur_vm = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
    _vm_limit = max(_cur_vm, 256 << 20) + (200 << 20)
    resource.setrlimit(resource.RLIMIT_AS, (_vm_limit, _vm_limit))

    signal.signal(signal.SIGALRM, _alarm)

    while True:
        item = in_q.get()
        if item is None:
            break
        batch_id, programs = item
        results = []
        for indices in programs:
            try:
                chain = []
                for idx in indices:
                    _, kind, data = TOKENS[idx]
                    if kind == 'atom':
                        chain.append(attrdict(data))
                    elif kind == 'quick':
                        popped = []
                        while not data.condition(popped) and chain:
                            popped.insert(0, chain.pop())
                        chain += data.quicklink(popped, [], 0)
                    else:  # hyper
                        if chain:
                            x = chain.pop()
                            chain.append(data(x, []))
                signal.setitimer(signal.ITIMER_REAL, TIMEOUT)
                result = variadic_chain(chain, INPUT())
                signal.setitimer(signal.ITIMER_REAL, 0)
                name = ''.join(TOKENS[idx][0] for idx in indices)
                # print(name, result)
                results.append((indices, result == TARGET, result))
            except TimeoutError:
                signal.setitimer(signal.ITIMER_REAL, 0)
                # Reset interpreter globals that may have been left mid-update
                # atoms['⁸'].call = lambda: INPUT
                # atoms['⁹'].call = lambda: 0
                results.append((indices, False, None))
            except Exception as e:
                # print(e)
                signal.setitimer(signal.ITIMER_REAL, 0)
                results.append((indices, False, None))
        out_q.put((batch_id, results))


def make_batches(n):
    arities = [TOKENS[i][2].arity if TOKENS[i][1] == 'atom' else 1 for i in range(n)]

    def valid(indices):
        for a, b in zip(indices, indices[1:]):
            if arities[a] == 0 and arities[b] == 0:
                return False
        return True

    gen = (idx for idx in product(range(n), repeat=N_TOKENS) if valid(idx))
    while True:
        batch = list(islice(gen, BATCH_SIZE))
        if not batch:
            break
        yield batch


def main():
    n = len(TOKENS)
    total = n ** N_TOKENS
    n_batches = (total + BATCH_SIZE - 1) // BATCH_SIZE
    print(f"Searching {total:,} {N_TOKENS}-token chains "
          f"({n} tokens, {n_batches:,} batches of {BATCH_SIZE}) "
          f"on {N_WORKERS} workers...", flush=True)

    out_q = mp.Queue()
    slots = []
    for _ in range(N_WORKERS):
        q = mp.SimpleQueue()
        p = mp.Process(target=_worker, args=(q, out_q), daemon=True)
        p.start()
        slots.append([p, q, None, None])  # [proc, in_q, start_time, batch_id]

    def restart_slot(i):
        p, q, _, _ = slots[i]
        p.kill(); p.join()
        nq = mp.SimpleQueue()
        np_ = mp.Process(target=_worker, args=(nq, out_q), daemon=True)
        np_.start()
        slots[i] = [np_, nq, None, None]

    def indices_to_name(indices):
        return ''.join(TOKENS[idx][0] for idx in indices)

    found = []
    submitted = 0        # programs submitted
    collected = 0        # programs whose results we have
    pending = {}         # batch_id -> slot_index
    exhausted = False
    t_start = time.monotonic()
    batch_iter = make_batches(n)
    next_batch_id = 0

    try:
        while not exhausted or pending:
            # Fill idle slots
            for i, slot in enumerate(slots):
                if slot[2] is None and not exhausted:
                    batch = next(batch_iter, None)
                    if batch is None:
                        exhausted = True
                        break
                    bid = next_batch_id
                    next_batch_id += 1
                    slot[1].put((bid, batch))
                    slot[2] = time.monotonic()
                    slot[3] = bid
                    pending[bid] = i
                    submitted += len(batch)
                    if submitted % 20_000 == 0:
                        pct = 100.0 * submitted / total
                        elapsed = time.monotonic() - t_start
                        print(f"  {elapsed} - {submitted:,}/{total:,} ({pct:.1f}%)  found: {len(found)}",
                              flush=True)

            # Reap slots whose batch has taken too long (worker probably crashed/stuck in C)
            now = time.monotonic()
            for i, slot in enumerate(slots):
                if slot[2] is not None and now - slot[2] > SLOT_TIMEOUT:
                    pending.pop(slot[3], None)
                    restart_slot(i)

            # Drain completed batches
            while True:
                try:
                    bid, results = out_q.get_nowait()
                except Exception:
                    break
                if bid not in pending:
                    continue  # stale result from a killed worker
                slot_i = pending.pop(bid)
                slots[slot_i][2] = None
                slots[slot_i][3] = None
                collected += len(results)
                for indices, match, result in results:
                    if match:
                        name = indices_to_name(indices)
                        found.append(name)
                        print(f"  FOUND: {name!r}  →  {result!r}", flush=True)

            time.sleep(0.005)

    finally:
        for p, q, _, _ in slots:
            p.kill()

    elapsed = time.monotonic() - t_start
    print(f"\nDone in {elapsed:.1f}s. {submitted:,} submitted, {len(found)} match(es).")
    print(f"Matches: {found}")


def profile_sample(n_samples=1000):
    """Run n_samples random programs single-threaded and profile with cProfile."""
    import cProfile, pstats, io, copy as copy_mod, random as random_mod

    n = len(TOKENS)
    arities = [TOKENS[i][2].arity if TOKENS[i][1] == 'atom' else 1 for i in range(n)]

    def valid(indices):
        for a, b in zip(indices, indices[1:]):
            if arities[a] == 0 and arities[b] == 0:
                return False
        return True

    # Pick n_samples random valid token sequences
    samples = []
    while len(samples) < n_samples:
        idx = tuple(random_mod.randrange(n) for _ in range(N_TOKENS))
        if valid(idx):
            samples.append(idx)

    signal.signal(signal.SIGALRM, _alarm)

    def _run():
        for indices in samples:
            try:
                chain = []
                for idx in indices:
                    _, kind, data = TOKENS[idx]
                    if kind == 'atom':
                        chain.append(attrdict(data))
                    elif kind == 'quick':
                        popped = []
                        while not data.condition(popped) and chain:
                            popped.insert(0, chain.pop())
                        chain += data.quicklink(popped, [], 0)
                    else:
                        if chain:
                            x = chain.pop()
                            chain.append(data(x, []))
                signal.setitimer(signal.ITIMER_REAL, TIMEOUT)
                variadic_chain(chain, INPUT())
                signal.setitimer(signal.ITIMER_REAL, 0)
            except Exception:
                signal.setitimer(signal.ITIMER_REAL, 0)

    pr = cProfile.Profile()
    pr.enable()
    _run()
    pr.disable()

    s = io.StringIO()
    ps = pstats.Stats(pr, stream=s).sort_stats('cumulative')
    ps.print_stats(30)
    print(s.getvalue())


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == 'profile':
        N_TOKENS = int(sys.argv[2]) if len(sys.argv) > 2 else 2
        profile_sample(int(sys.argv[3]) if len(sys.argv) > 3 else 1000)
    else:
        mp.set_start_method("fork")
        main()
