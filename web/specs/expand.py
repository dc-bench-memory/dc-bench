#!/usr/bin/env python3
"""
The expansion step: human_written.md -> AI_written.md, by a pinned model.

    export ANTHROPIC_API_KEY=...
    ../.venv/bin/python specs/expand.py northwind [--force]

Writes specs/<domain>/AI_written.md with the source hash, the prompt hash and
the model recorded in it, then validates the result. Temperature is 0 and the
model is pinned, so the same inputs give the same file; a domain is expanded
once and the file is committed.

Transport is stdlib urllib: one dependency less to pin, and the request is
small. --dry-run prints the prompt instead of sending it, and --replay <file>
uses a saved response, which is how the tests exercise this without a key.
"""
import argparse
import datetime
import hashlib
import json
import os
import subprocess
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL = "claude-opus-5"
MAX_TOKENS = 32000
URL = "https://api.anthropic.com/v1/messages"


def sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def build_prompt(domain):
    p = {n: os.path.join(HERE, n) for n in ("blocks.md",)}
    human = os.path.join(HERE, domain, "human_written.md")
    template = os.path.join(HERE, "templates", "AI_written.template.md")
    prompt = os.path.join(HERE, "prompts", "expand.md")
    header = {
        "source": f"{domain}/human_written.md",
        "source_sha256": sha(human),
        "model": MODEL,
        "prompt_sha256": sha(prompt),
        "temperature": 0,
        "date": datetime.date.today().isoformat(),
        "template_version": 2,
    }
    body = "\n\n".join([
        open(prompt).read(),
        "# blocks.md\n\n" + open(p["blocks.md"]).read(),
        f"# {domain}/human_written.md\n\n" + open(human).read(),
        "# AI_written.template.md\n\n" + open(template).read(),
        "# The header to use, verbatim, in the `generated` block\n\n```yaml\ngenerated:\n"
        + "".join(f"  {k}: {json.dumps(v)}\n" for k, v in header.items()) + "```",
    ])
    return body, header


def call(body, key, timeout=600):
    req = urllib.request.Request(
        URL, method="POST",
        headers={"content-type": "application/json", "x-api-key": key,
                 "anthropic-version": "2023-06-01"},
        data=json.dumps({"model": MODEL, "max_tokens": MAX_TOKENS, "temperature": 0,
                         "messages": [{"role": "user", "content": body}]}).encode())
    with urllib.request.urlopen(req, timeout=timeout) as r:
        out = json.loads(r.read().decode())
    return "".join(b["text"] for b in out["content"] if b["type"] == "text")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("domain")
    ap.add_argument("--force", action="store_true", help="overwrite an existing file")
    ap.add_argument("--dry-run", action="store_true", help="print the prompt and stop")
    ap.add_argument("--replay", help="use a saved response instead of calling the API")
    a = ap.parse_args()

    out = os.path.join(HERE, a.domain, "AI_written.md")
    if os.path.exists(out) and not a.force:
        print(f"{out} exists; pass --force to regenerate it")
        return 1
    body, header = build_prompt(a.domain)
    if a.dry_run:
        print(body)
        return 0
    if a.replay:
        text = open(a.replay).read()
    else:
        key = os.environ.get("ANTHROPIC_API_KEY")
        if not key:
            print("ANTHROPIC_API_KEY is not set", file=sys.stderr)
            return 2
        print(f"expanding {a.domain} with {MODEL} ({len(body):,} chars of prompt)")
        text = call(body, key)
    text = text.strip()
    if text.startswith("```"):                    # strip a wrapper fence if one appears
        text = text.split("\n", 1)[1].rsplit("```", 1)[0]
    open(out, "w").write(text.rstrip() + "\n")
    print(f"wrote {out} ({len(text):,} chars)")
    r = subprocess.run([sys.executable, os.path.join(HERE, "validate.py"), a.domain],
                       capture_output=True, text=True)
    print(r.stdout.strip())
    return r.returncode


if __name__ == "__main__":
    raise SystemExit(main())
