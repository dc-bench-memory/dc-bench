#!/usr/bin/env python3
"""Render fixed-viewport screenshots of v4's compiled, local-only HTML.

    python shots.py [domain ...]            # representative screen contact sheets
    python shots.py [domain] --pair         # compare paired decision PNG hashes
"""

import hashlib
import itertools
import os
import shutil
import signal
import subprocess
import tempfile
import time
import sys
import urllib.parse

import cases as CS
import checks as C
import domains
from engine.surface import profile
import policy as PL
import preview as PV
import rollout as RO


HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "reports", "shots")
CHROME_CANDIDATES = (
    os.environ.get("CHROME"),
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    shutil.which("google-chrome"),
    shutil.which("chromium"),
)


def _chrome():
    return next((path for path in CHROME_CANDIDATES if path and os.path.exists(path)), None)


def _url(path):
    return "file://" + urllib.parse.quote(os.path.abspath(path))


def _viewport(key):
    return profile(domains.get(key).SITE.get("surface", "web"))["viewport"]


def shoot(page_html, path, key):
    """Render one self-contained observation with a stable local Chrome setup."""
    chrome = _chrome()
    if not chrome:
        raise SystemExit("Chrome or Chromium is required for screenshots; set CHROME to its executable")
    source = path[:-4] + ".html"
    with open(source, "w") as handle:
        handle.write(PV.standalone(page_html, key, domains.get(key).SITE.get("surface", "web")))
    width, height = _viewport(key)
    # A throwaway profile inside reports/, so headless Chrome never touches the
    # user's own profile. Background services are switched off for the same reason.
    profile_dir = tempfile.mkdtemp(prefix=".chrome-profile-", dir=OUT)
    if os.path.exists(path):
        os.remove(path)
    # Headless Chrome on macOS writes the screenshot and then may never exit, so
    # wait for the PNG to settle and stop the whole process group ourselves.
    proc = subprocess.Popen(
        [chrome, "--headless=new", "--disable-gpu", "--hide-scrollbars",
         f"--user-data-dir={profile_dir}", "--disable-crash-reporter", "--disable-breakpad",
         "--disable-background-networking", "--disable-component-update", "--disable-sync",
         "--no-service-autorun", "--password-store=basic", "--use-mock-keychain",
         "--no-first-run", "--no-default-browser-check",
         "--force-device-scale-factor=1", "--force-color-profile=srgb",
         f"--window-size={width},{height}", f"--screenshot={path}", _url(source)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        deadline, last = time.time() + 90, -1
        while time.time() < deadline:
            size = os.path.getsize(path) if os.path.exists(path) else -1
            if size > 0 and size == last:
                break
            if proc.poll() is not None and size <= 0:
                break
            last = size
            time.sleep(0.5)
        else:
            raise RuntimeError(f"Chrome produced no screenshot for {path} within 90 s")
    finally:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait()
        if os.path.exists(source):
            os.remove(source)
        shutil.rmtree(profile_dir, ignore_errors=True)
    return os.path.exists(path)


def _interesting(dom, pages):
    chosen, seen = [], set()

    def take(page_id, note):
        if page_id and page_id in pages and page_id not in seen:
            seen.add(page_id)
            chosen.append((page_id, note))

    take(dom.SITE["start"], "entry")
    take(next((name for name in sorted(pages) if name.startswith("browse")), None), "listing")
    take(next((name for name in sorted(pages) if pages[name]["controls"]), None), "action")
    take(next((name for name in sorted(pages) if name.endswith(".review")), None), "review")
    take(next(iter(sorted(dom.FACT_PAGES.values())), None), "fact")
    return chosen


def _sheet(key, images, note):
    tiles = "".join(f'<figure><img src="{os.path.basename(path)}" alt="{label}"><figcaption>{label} · {page}</figcaption></figure>'
                    for page, label, path in images)
    style = """body{margin:0;background:#10151a;color:#e7edf2;font:13px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}
main{padding:1.2rem}.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(20rem,1fr));gap:1rem}figure{margin:0;background:#1b252d;border:1px solid #30414d}img{width:100%;display:block}figcaption{padding:.5rem .65rem;color:#b8c5ce}p{color:#b8c5ce}"""
    path = os.path.join(OUT, f"{key}.html")
    with open(path, "w") as handle:
        handle.write(f"<!doctype html><html><head><meta charset='utf-8'><title>{key} screenshots</title><style>{style}</style></head>"
                     f"<body><main><h1>{key}</h1><p>{note}</p><div class='grid'>{tiles}</div></main></body></html>")
    return path


def render_sheets(keys):
    os.makedirs(OUT, exist_ok=True)
    import themes
    for key in keys:
        dom = domains.get(key)
        facts = {name: values[-1] for name, values in dom.WORLD_FACTS.items()}
        pages = C.render(dom, facts, PL.initial_state(dom))
        images = []
        for page_id, label in _interesting(dom, pages):
            path = os.path.join(OUT, f"{key}-{label}.png")
            if shoot(pages[page_id]["html"], path, key):
                images.append((page_id, label, path))
        sheet = _sheet(key, images, themes.theme(key, dom.SITE.get("surface", "web"))["note"])
        print(f"{key}: {len(images)} screenshots -> {sheet}")


def pair_identical(key):
    """Check one valid pair of every available intervention type for pixel identity."""
    os.makedirs(OUT, exist_ok=True)
    dom = domains.get(key)
    found = {}
    for values in itertools.product(*dom.WORLD_FACTS.values()):
        facts = dict(zip(dom.WORLD_FACTS, values))
        trajectory = RO.build(dom, C.render(dom, facts, PL.initial_state(dom)), facts)
        for case in CS.enumerate_cases(dom, trajectory):
            if case["valid"] and case["type"] not in found:
                found[case["type"]] = case
    if not found:
        raise SystemExit(f"{key}: no valid cases found")
    ok = True
    for kind, case in sorted(found.items()):
        hashes = []
        for arm, page in (("A", case["decision_html"]), ("B", case["decision_html_b"])):
            path = os.path.join(OUT, f"_pair-{key}-{kind}-{arm}.png")
            shoot(page, path, key)
            hashes.append(hashlib.sha256(open(path, "rb").read()).hexdigest())
        same = hashes[0] == hashes[1]
        print(f"{key} {kind:<9} {'IDENTICAL' if same else 'DIFFER'} {hashes[0][:16]}")
        ok &= same
    return ok


if __name__ == "__main__":
    args = [arg for arg in sys.argv[1:] if not arg.startswith("--")]
    keys = args or sorted(domains.ALL)
    if "--pair" in sys.argv:
        raise SystemExit(0 if all(pair_identical(key) for key in keys) else 1)
    render_sheets(keys)
