"""A memory that replays a released condition's memories (for the end-to-end test).

It identifies the history by the steps it has seen, so it exercises the harness's
step feeding and its shared-prefix copying, and renders exactly the released memory.
"""
import hashlib
import json
import os
import threading

import dcbench

_LOCK = threading.Lock()
_STATES = None


def _key(steps):
    h = hashlib.sha256()
    for s in steps:
        h.update(json.dumps([s.index, s.action, s.observation]).encode())
    return h.hexdigest()


def _states():
    global _STATES
    with _LOCK:
        if _STATES is None:
            root, cond = os.environ["DCBENCH_DATA"], os.environ.get("REPLAY_CONDITION", "ledger_events")
            _STATES = {}
            for d in dcbench.data.DOMAINS:
                arms = {}
                with open(os.path.join(root, d, f"{d}_release_{cond}_arms.jsonl")) as fh:
                    for line in fh:
                        r = json.loads(line)
                        arms[r["arm_id"]] = r["state"]
                for c in dcbench.load_cases(root, [d]):
                    for arm in "AB":
                        _STATES[_key(c.history(arm))] = arms[c.pair_id + arm]
        return _STATES


class ReplayMemory(dcbench.Memory):
    def reset(self, task, rules):
        self.steps = []

    def update(self, step):
        self.steps.append(step)

    def render(self):
        return _states()[_key(self.steps)]
