"""Ordering, concurrency and sharding for the state builders.

Used by memory.py and external.py. NOTHING HERE CHANGES WHAT A METHOD COMPUTES:
every prompt, schedule, budget and sampling setting lives in those two files and
is untouched. This module only decides which (case, arm) runs when, on which
thread, against which server, and in which shard -- and a state is a function of
its prefix key alone (greedy decoding, key = sha256 over method, task, rules and
every step so far), so none of that can change a state's content. Only how many
times it is computed.

WHY THE OLD ORDER WASTED CALLS. Jobs were one pair per thread, in file order. A
build.py export writes all pairs of one task next to each other, and pairs of one
task share their opening steps -- measured at 33-42% of distinct prefixes across
pairs. So the pairs that share the most were exactly the ones started at the same
moment, on different threads, and each computed the shared opening itself: a
cache key is only written when its state is DONE, and nothing marked it as being
computed. Two states for one key could then also disagree (continuous batching is
not bit-deterministic), which is how a cache once held 18,415 conflicting keys.

THE FIX has two independent parts:
  1. Store.compute (memory.py) registers a key as in flight; a second thread that
     reaches it waits for the first instead of recomputing. One key, one call,
     one state -- whatever the schedule.
  2. Work is grouped by PREFIX ROOT -- (task, rules), the two inputs the key hash
     starts from; a world's rules are part of it -- because no prefix can be
     shared between different roots and every sharing prefix is inside one.

SCHEDULES (--schedule):
  task  one unit per prefix root: all arms of one task run sequentially on one
        thread, A before B, pairs in file order; different tasks in parallel,
        largest first. Every reuse is a cache hit, by construction.
  arm   one unit per (case, arm), submitted root by root. Arms of one task run
        concurrently and meet in Store.compute: the first to reach a shared
        prefix computes it, the others wait and follow. Same call count as
        `task`, more concurrency inside a big task (a task's prefix tree is
        walked in its depth, not its size).
  pair  the previous behaviour, kept for the equivalence test: one unit per
        pair in file order, no in-flight dedup.

THE DEFAULT IS `arm`, measured, not assumed (fake server, constant 20 ms per
call, deskflow's 100 pairs, ledger_check, 48 workers; tests/test_scheduling.py
proves the outputs identical):
        old (pair)  7,687 calls   8.9 s
        task        5,599 calls  10.2 s   <- fewest calls, but a big task's
        arm         5,599 calls   7.8 s      prefix tree walks one node at a time
`task` pays for its call saving in makespan: deskflow's largest task holds 327
distinct prefixes, against a depth of at most 95 steps, so walking it on one
thread puts 327 calls on the critical path where `arm` puts about 95. `arm`
saves exactly the same calls -- Store.compute makes any shared key a wait,
never a second call -- without serialising the branches. MERIDIAN_SCHEDULE
or --schedule task selects the strict one-thread-per-task order.
"""
import concurrent.futures as cf
import glob
import hashlib
import json
import os
import threading

SCHEDULES = ("task", "arm", "pair")
DEFAULT_SCHEDULE = os.environ.get("MERIDIAN_SCHEDULE", "arm")

# How many concurrent calls one vLLM server is given by default. Measured on the
# A40 actors, throughput was still rising at 28 in-flight requests; vLLM's own
# scheduler admits up to max_num_seqs (256 by default), so 48 stays well inside
# what the server accepts. Override per run with --workers, or globally here.
WORKERS_PER_SERVER = int(os.environ.get("MERIDIAN_WORKERS_PER_SERVER", "48"))


def split_urls(base_url):
    """'http://a/v1,http://b/v1' -> ['http://a/v1', 'http://b/v1']."""
    urls = [u.strip() for u in (base_url or "").split(",") if u.strip()]
    if not urls:
        raise ValueError("--base-url is empty")
    return urls


def default_workers(n_servers):
    return WORKERS_PER_SERVER * max(1, n_servers)


# ------------------------------------------------------------ prefix roots

def root_of(case):
    """What every state key of this case descends from, besides the method."""
    return (case["task"], case.get("rules", ""))


def prefix_keys(case):
    """Method-free identities of every step prefix of both arms. The key a
    builder actually uses also covers the method and STATE_TAG, which are
    constant within one build, so the SHARING structure is exactly this."""
    out = []
    for t in ("A", "B"):
        h = hashlib.sha256(f"{case['task']}|{case.get('rules', '')}".encode())
        for s in case["arms"][t]:
            h.update(json.dumps([s["action"], s["text"]]).encode())
            out.append(h.digest())
    return out


def prefix_count(cases):
    """Distinct step prefixes over these cases: what a perfectly deduplicated
    build walks. Model calls are this times the method's calls per step."""
    seen = set()
    for c in cases:
        seen.update(prefix_keys(c))
    return len(seen)


def group_cases(cases):
    """Cases grouped by prefix root, file order kept inside a group, groups
    ordered by distinct prefixes, largest first (the longest-processing-time
    greedy: the biggest task starts first, so it is not the one left running
    alone at the end). Ties keep file order."""
    groups = {}
    for c in cases:
        groups.setdefault(root_of(c), []).append(c)
    sized = [(prefix_count(g), i, g) for i, g in enumerate(groups.values())]
    sized.sort(key=lambda x: (-x[0], x[1]))
    return [g for _, _, g in sized]


# ------------------------------------------------------------------ shards

def parse_shard(spec):
    """'2/4' -> (2, 4); None or '' -> (0, 1). Shards are numbered from 0."""
    if not spec:
        return 0, 1
    i, n = (int(x) for x in str(spec).split("/"))
    if not (n >= 1 and 0 <= i < n):
        raise ValueError(f"bad shard {spec!r}: need I/N with 0 <= I < N")
    return i, n


def shard_plan(cases, n):
    """Assign whole prefix roots to n shards, balanced by distinct prefixes.

    Deterministic in the mem file alone, so v4_shard.py (which plans) and the
    builder (which filters) compute the same split independently. Roots never
    straddle shards, and no prefix is shared across roots, so shards are
    disjoint in cache keys: two shards can never write the same key.
    -> ({root: shard index}, [prefix load per shard])
    """
    load, owner = [0] * n, {}
    for g in group_cases(cases):
        b = min(range(n), key=lambda i: (load[i], i))
        load[b] += prefix_count(g)
        owner[root_of(g[0])] = b
    return owner, load


def shard_cases(cases, spec):
    i, n = parse_shard(spec)
    if n == 1:
        return cases
    owner, _ = shard_plan(cases, n)
    return [c for c in cases if owner[root_of(c)] == i]


def shard_suffix(spec):
    i, n = parse_shard(spec)
    return "" if n == 1 else f".shard{i}of{n}"


def cache_paths(main):
    """Every cache file a build of `main` may read: the shard caches written by
    task-disjoint shard builds, then the main file itself (read last, so on a
    duplicated key it wins, as the last line of one file always did)."""
    stem = main[:-len(".jsonl")] if main.endswith(".jsonl") else main
    return sorted(glob.glob(glob.escape(stem) + ".shard*of*.jsonl")) + [main]


def done_marker(main, spec):
    """Written by a shard build that finished; the fleet finalises a job once
    every shard of it has one."""
    d, b = os.path.split(main)
    stem = b[:-len(".jsonl")] if b.endswith(".jsonl") else b
    return os.path.join(d, f".done.{stem}{shard_suffix(spec)}")


# ---------------------------------------------------------------- dispatch

def build(cases, arm_fn, clients, workers, schedule, progress=None):
    """Run arm_fn(case, arm, client) for both arms of every case.

    -> {pair_id: (result_A, result_B)}. A failure in one unit does not cancel
    the others (as before); the first failure is re-raised once all finish.
    Clients are assigned per unit in round-robin -- per ROOT under `task` and
    `arm`, so one task's calls all reach the same server and its prefix cache.
    """
    if schedule not in SCHEDULES:
        raise ValueError(f"unknown schedule {schedule!r}")
    n_cl = len(clients)
    out, lock, done = {}, threading.Lock(), [0]

    def record(c, t, r):
        with lock:
            slot = out.setdefault(c["pair_id"], {})
            slot[t] = r
            if len(slot) == 2:
                done[0] += 1
                if progress:
                    progress(done[0], len(cases))

    units = []
    if schedule == "pair":
        for i, c in enumerate(cases):
            units.append([(c, "A", clients[i % n_cl]), (c, "B", clients[i % n_cl])])
    elif schedule == "task":
        for gi, g in enumerate(group_cases(cases)):
            cl = clients[gi % n_cl]
            units.append([(c, t, cl) for c in g for t in ("A", "B")])
    else:  # arm
        for gi, g in enumerate(group_cases(cases)):
            cl = clients[gi % n_cl]
            units.extend([(c, t, cl)] for c in g for t in ("A", "B"))

    def run(unit):
        for c, t, cl in unit:          # arm A first: B then resumes A's prefix
            record(c, t, arm_fn(c, t, cl))

    first = None
    with cf.ThreadPoolExecutor(max(1, workers)) as ex:
        futs = [ex.submit(run, u) for u in units]
        for f in cf.as_completed(futs):
            e = f.exception()
            if e is not None and first is None:
                first = e
    if first is not None:
        raise first
    return {pid: (v["A"], v["B"]) for pid, v in out.items()}
