#!/usr/bin/env python3
"""Every built prompt must carry an answer instruction run_v3 recognises.

    python verify_tails.py

reasoning_prompt() swaps a known answer instruction for a reasoning one and
raises if it finds none. That raise happens inside a worker thread, so the pool
swallows it, the run exits 0 having scored nothing, and the only trace is an
empty result file. One misspelt surface noun cost every pocketflow L2 row this
way. Checking the prompts directly, before any scoring, turns that into a
one-second failure with the offending tail printed.
"""
import glob, json, os, sys
ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
from run_v3 import reasoning_prompt

DOMAINS = ("deskflow", "pocketflow", "retaildesk")
bad = {}
checked = 0
for d in DOMAINS:
    for path in glob.glob(os.path.join(ROOT, "outputs", d, f"{d}_release*_arms.jsonl")) + \
                glob.glob(os.path.join(ROOT, "outputs", d, f"{d}_release*_probes.jsonl")):
        with open(path) as fh:
            line = fh.readline()
        if not line:
            continue
        checked += 1
        try:
            reasoning_prompt(json.loads(line)["prompt"])
        except ValueError:
            tail = json.loads(line)["prompt"][-90:].replace("\n", "\\n")
            bad.setdefault(tail, []).append(os.path.basename(path))
print(f"checked {checked} prompt files across {len(DOMAINS)} domains")
if bad:
    print(f"\nFAIL: {len(bad)} unrecognised answer instruction(s)")
    for tail, files in bad.items():
        print(f"\n  ...{tail}")
        print(f"     in {len(files)} file(s), e.g. {files[0]}")
    sys.exit(1)
print("PASS: every prompt tail is recognised")
