#!/usr/bin/env python3
"""Is this text language, or is it token salad?

One question, asked in four places -- the actor probe before a run, the smoke
test, the runtime guard inside run_v3, and forensic audits of rows already on
disk -- so it lives in one file.

WHY THIS EXISTS. The scoring path uses constrained decoding: `structured_outputs`
forces a well-formed object whose `answer` is drawn from the option list. A model
whose weights are producing nonsense therefore still yields a parseable,
scoreable row. An actor that had been dead since the moment it started serving
went unnoticed for 8,183 rows, because every structural check it could have
failed was being satisfied on its behalf. Only a check on the CONTENT catches
that, and the check has to be on the model's own prose -- never on whether the
JSON parsed.

WHY THESE THRESHOLDS. Measured, not guessed, on 1,500 sampled `reasoning`
strings from each of the two corpora we have ground truth for -- the healthy 9B
reader and the broken 27B actor:

                      healthy (median / p5)      broken (median / p95)
  non-ascii fraction      0.000 / 0.000            0.145 / 0.178
  common-word fraction    0.444 / 0.357            0.000 / 0.017
  distinct common words  13     / 7                0     / 2

Every gap is more than an order of magnitude, and the rule below sits in the
middle of each. It scores 100.0% on the healthy sample and 0.0% on the broken
one. Salad is sampled from a corrupted distribution over a 248k vocabulary, so
it lands on CJK and code-fragment tokens and essentially never on function
words; that is the signal, and it is not a subtle one.

WHY A WORD LIST RATHER THAN A MODEL. It runs inline on every result row, and it
must have no dependency that could itself fail while being the thing that
detects failure.
"""
import re

COMMON = frozenset("""
the a an is are was were be been being to of in on for it its this that these
those and or not but with as at by from into over after before then than so if
because however therefore while when where which what who whom why how
i we you he she they them their there here
page pages click clicks clicked action actions user step steps task state
option options answer choose choosing select selected need needs should must
have has had do does did can could would will shall may might
correct incorrect wrong right first last next previous same different
cart item items order orders date time seat seats room booking ticket
""".split())

MIN_WORDS = 8          # below this there is not enough text to judge
MIN_DISTINCT = 4       # healthy p5 is 7; broken p95 is 2
MIN_COMMON = 0.18      # healthy p5 is 0.357; broken p95 is 0.017
MAX_NONASCII = 0.02    # healthy p95 is 0.001; broken p5 is 0.038


def _words(text):
    # one-letter tokens are dropped: salad is full of stray "i" and "a", which
    # would otherwise carry it over the common-word threshold on their own
    return [w for w in re.findall(r"[a-zA-Z']+", (text or "").lower()) if len(w) > 1]


def judgeable(text):
    """Enough text to have an opinion about? Short answers are not salad."""
    return len(_words(text)) >= MIN_WORDS


def coherent(text):
    """True if `text` reads as English prose about this task."""
    w = _words(text)
    if len(w) < MIN_WORDS:
        return False
    hits = [x for x in w if x in COMMON]
    if len(set(hits)) < MIN_DISTINCT or len(hits) / len(w) < MIN_COMMON:
        return False
    t = text or ""
    return sum(1 for c in t if not c.isascii()) / max(len(t), 1) <= MAX_NONASCII


def rate(texts):
    """(coherent fraction, number judged) over texts long enough to judge.

    Texts too short are excluded rather than failed: a model legitimately
    answering in three words is not salad, and counting it as such would make the
    guard fire on healthy output.
    """
    judged = [t for t in texts if judgeable(t)]
    if not judged:
        return None, 0
    return sum(coherent(t) for t in judged) / len(judged), len(judged)
