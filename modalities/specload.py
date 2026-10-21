"""
Read the specification files.

    specload.load("_fixture") -> everything the compiler needs, already validated

The fenced yaml blocks are the machine-readable part of each file; the prose
around them is for the people who write and review them.
"""

import hashlib
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "specs"))
import yaml                                                        # noqa: E402

SPECS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "specs")


def _blocks(path):
    return [yaml.safe_load(b) for b in
            re.findall(r"```yaml\n(.*?)```", open(path).read(), re.S)]


def _first(parts, key, default=None):
    got = next((p for p in parts if isinstance(p, dict) and key in p), None)
    return got[key] if got else default


def _sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def library():
    out = {}
    for b in _blocks(os.path.join(SPECS, "blocks.md")):
        for entry in b or []:
            out[entry["block"]] = entry
    return out


def domains():
    return sorted(d for d in os.listdir(SPECS)
                  if os.path.isfile(os.path.join(SPECS, d, "AI_written.md")))


_BOOLEAN = {"true", "false", "yes", "no"}


def _normalise(copy):
    """Index a fact's lines by its values.

    YAML gives "true"/"false" as strings when they are quoted, so a binary fact
    is re-keyed to real booleans. A fact with other values (a deadline of 2 or 5
    days) keeps its keys: mapping those through a truth test would collapse them
    all onto False, and every world would show the same line.
    """
    for fact, lines in (copy.get("facts") or {}).items():
        if {str(k).lower() for k in lines} <= _BOOLEAN:
            copy["facts"][fact] = {str(k).lower() in ("true", "yes"): v
                                   for k, v in lines.items()}
    return copy


def load(key):
    """Both files of one domain, plus the block library and the hashes."""
    hp = os.path.join(SPECS, key, "human_written.md")
    ap = os.path.join(SPECS, key, "AI_written.md")
    human, ai = _blocks(hp), _blocks(ap)
    gen = _first(ai, "generated", {})
    if gen.get("source_sha256") != _sha(hp):
        raise ValueError(f"{key}: AI_written.md was generated from a different "
                         f"human_written.md; regenerate it")
    return {
        "key": key,
        "head": _first(human, "domain"),
        "facts": _first(human, "facts", {}),
        "structure": _first(human, "structure", {}),
        "types": [p for p in human if isinstance(p, dict) and "task_type" in p],
        "records": _first(ai, "records", {}),
        "copy": _normalise(_first(ai, "copy", {})),
        "tasks": _first(ai, "tasks", []),
        "decisions": _first(ai, "decisions", []),
        "library": library(),
        "hashes": {"human": _sha(hp), "ai": _sha(ap),
                   "blocks": _sha(os.path.join(SPECS, "blocks.md")),
                   "generated_by": gen.get("model"), "prompt": gen.get("prompt_sha256")},
    }
