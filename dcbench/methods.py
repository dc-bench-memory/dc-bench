"""Small reference methods, also used as examples and in the tests.

    dcbench eval --method dcbench.methods:BM25 ...
    dcbench eval --method dcbench.methods:RecentSteps ...
"""
import collections
import math
import re

from .memory import ExternalMemory, HistorySelection
from . import prompts

_WORD = re.compile(r"[a-z0-9]+")


def _toks(s):
    return _WORD.findall(s.lower())


class BM25(ExternalMemory):
    """The paper's BM25 baseline: index each step, return the top 5 in step order.

    With the default (agent-written) query this reproduces the released
    `bm25_genq` memories exactly.
    """

    k = 5
    k1, b = 1.5, 0.75

    def reset(self, task, rules):
        super().reset(task, rules)
        self.docs = []

    def insert(self, step):
        self.docs.append(prompts.chunk_text(step.index, step.action, step.observation))

    def retrieve(self, query):
        tf = [collections.Counter(_toks(d)) for d in self.docs]
        lens = [sum(t.values()) for t in tf]
        avg = (sum(lens) / len(lens)) if lens else 0.0
        df = collections.Counter()
        for t in tf:
            df.update(t.keys())
        n = len(self.docs)
        idf = {w: math.log(1 + (n - c + 0.5) / (c + 0.5)) for w, c in df.items()}
        scored = []
        for i, f_i in enumerate(tf):
            s = 0.0
            for w in _toks(query):
                if w in f_i:
                    f = f_i[w]
                    s += idf[w] * f * (self.k1 + 1) / (
                        f + self.k1 * (1 - self.b + self.b * lens[i] / (avg or 1)))
            scored.append((s, i))
        scored.sort(key=lambda x: (-x[0], x[1]))
        hits = [i for s, i in scored[: self.k] if s > 0]
        return [self.docs[i] for i in sorted(hits)]


class RecentSteps(HistorySelection):
    """The most recent whole steps that fit a token budget (estimated as chars / 3).

    Close to the paper's "recent steps, 6k-token budget" reference, but laid out in
    the memory template rather than the paper's history layout, so its scores are
    not identical to that row.
    """

    budget_tokens = 6144

    def select(self, steps):
        kept, used = [], 0
        for s in reversed(steps):
            n = len(s.text()) // 3
            if used + n > self.budget_tokens:
                break
            kept.append(s)
            used += n
        return kept[::-1]


class LastK(HistorySelection):
    """The last k raw steps."""

    k = 8

    def select(self, steps):
        return steps[-self.k:]
