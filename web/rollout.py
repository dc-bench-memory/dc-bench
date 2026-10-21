"""
Trajectories as walks over the compiled site.

The walk follows the site's own shortest completion (golden.py): at each step it
either presses a control the search says is golden here, or moves along a golden
link. Detours of varying length are inserted before the requirements, so that
how far back an intervention sits is not fixed by which requirement it is.

Two invariants carry over from v2: routes emit every page they pass through, so
the walk stays link-legal; and the fact pages are visited once, in the opening
survey, so an observation of a fact is a single observation.
"""

import hashlib
import random
from collections import deque

import domains
import golden as G
import graph as GR
import policy as PL


def world_rng(dom, facts):
    """One RNG per (task, world), seeded from its content.

    A single RNG threaded through every world made each world's walk depend on
    how many draws the earlier ones happened to consume.
    """
    key = f"{domains.uid(dom)}|" + "|".join(f"{k}={facts[k]}" for k in sorted(facts))
    return random.Random(int(hashlib.sha256(key.encode()).hexdigest()[:16], 16))


def route(G_, src, dst, avoid=()):
    """Shortest link path, avoiding `avoid` except as the destination."""
    if src == dst:
        return [src]
    try:
        return _bfs(G_, src, dst, set(avoid) - {dst})
    except AssertionError:
        return _bfs(G_, src, dst, set())


def _bfs(G_, src, dst, avoid):
    prev, q = {src: None}, deque([src])
    while q:
        c = q.popleft()
        for n in sorted(G_[c]):
            if n in prev or n in avoid:
                continue
            prev[n] = c
            if n == dst:
                path = [n]
                while prev[path[-1]] is not None:
                    path.append(prev[path[-1]])
                return path[::-1]
            q.append(n)
    raise AssertionError(f"no route {src} -> {dst}")


def build(dom, pages, facts, rng=None, detours=2):
    """One trajectory: survey the facts, then complete the task, with detours."""
    rng = rng or world_rng(dom, facts)
    gold = G.for_task(dom, facts)
    links = GR.links_of(pages)
    avoid = set(dom.DECLARED_STATE_PAGE.values()) | set(dom.FACT_PAGES.values())
    start = dom.SITE["start"]
    steps = [{"kind": "navigate", "page": start, "control": None}]
    cur = start

    targets = list(dom.SURVEY)
    rng.shuffle(targets)
    for t in targets:
        for p in route(links, cur, t, avoid)[1:]:
            steps.append({"kind": "navigate", "page": p, "control": None})
        cur = t

    state, decisions = PL.initial_state(dom), []
    last_req, guard = None, 0
    while gold.to_go(cur, state):
        guard += 1
        if guard > 400:
            tail = " -> ".join(x["page"] for x in steps[-12:])
            raise AssertionError(f"{domains.uid(dom)} {facts}: walk did not finish at {cur}; "
                                 f"last steps: {tail}")
        here = gold.at(cur, state)
        if not here:
            break
        req = gold.next_requirement(cur, state)
        # a wander of varying length when a NEW requirement becomes the next one,
        # so how far back an intervention sits is not fixed by which one it is
        if req != last_req and req != dom.TERMINAL[0]:
            last_req = req
            for _ in range(rng.randint(0, 3)):
                opts = [o for o in sorted(links[cur]) if o not in avoid and gold.at(o, state)]
                if not opts:
                    break
                nxt = rng.choice(opts)
                decisions.append({"step_index": len(steps), "page": cur, "control": req,
                                  "state": dict(state)})
                steps.append({"kind": "navigate", "page": nxt, "control": None})
                cur = nxt
            continue
        decisions.append({"step_index": len(steps), "page": cur, "control": req,
                          "state": dict(state)})
        controls = sorted(e for e in here if e in pages[cur]["controls"])
        if controls:
            steps.append({"kind": "use", "page": cur, "control": controls[0], "outcome": "ok"})
            if controls[0] == dom.TERMINAL[0]:
                break                       # the task is placed; the walk ends here
            state = PL.apply_control(dom, state, controls[0])
        else:
            nxt = sorted(here)[0]
            steps.append({"kind": "navigate", "page": nxt, "control": None})
            cur = nxt
    return {"facts": facts, "steps": steps, "decisions": decisions}


def check(dom, pages, traj):
    G, fails = GR.links_of(pages), []
    prev = None
    used_at = {}
    for i, s in enumerate(traj["steps"]):
        if s["kind"] == "navigate":
            if prev is not None and s["page"] not in G[prev]:
                fails.append(f"[R1] step {i}: {prev} -> {s['page']} not a link")
            prev = s["page"]
        else:
            if s["control"] not in pages[s["page"]]["controls"]:
                fails.append(f"[R3] step {i}: {s['control']} not on {s['page']}")
            if prev is not None and s["page"] != prev:
                fails.append(f"[R2] step {i}: used {s['control']} on {s['page']} "
                             f"while standing on {prev}")
            for _v in dom.SETS.get(s['control'], {}):     # the terminal sets nothing
                used_at[_v] = i
    # NOTE: v2 also forbade revisiting a state page after its control fired.
    # That was a proxy for the invariant that actually matters -- arms differing
    # at exactly one step -- and on a real site it is unachievable: the page you
    # go to next is often the page showing what you just did (add to basket,
    # then open the basket). The real invariant is enforced per test case in
    # cases.py, which renders every step under the state at that moment and
    # discards any pair that differs in more than one place.
    return fails
