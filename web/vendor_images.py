#!/usr/bin/env python3
"""
Vendor product imagery from Wikimedia Commons, licence first.

    ../.venv/bin/python vendor_images.py northwind railplan ...

A citation is not a licence. Only files whose own metadata says they may be
redistributed are accepted -- CC0, public domain, or CC BY; share-alike is
excluded on purpose, because its terms would propagate into anything built from
this dataset. What the metadata said is written beside the file, so the claim
can be re-checked without trusting this script.

Images are downloaded ONCE and committed. A build never touches the network, so
two machines render the same pixels -- which is what lets the pair property
(the two arms' decision pages are byte-identical) carry over to a screenshot.
"""
import hashlib
import html
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "images")
API = "https://commons.wikimedia.org/w/api.php"
UA = "meridian-benchmark/0.1 (research dataset; images vendored with attribution)"
FREE = re.compile(r"^(cc0|public domain|pdm|cc by [234]\.0)$", re.I)
WIDTH = 640


def clean(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", s or ""))).strip()


def api(params, tries=7):
    url = API + "?" + urllib.parse.urlencode({**params, "format": "json"})
    for n in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            return json.load(urllib.request.urlopen(req, timeout=30))
        except Exception as e:                      # 429 and transient failures
            if n == tries - 1:
                raise
            time.sleep(3 * (n + 1))          # Commons rate-limits; back off gently
    return {}


def candidates(term, want=8):
    d = api({"action": "query", "generator": "search",
             "gsrsearch": f"{term} filetype:bitmap", "gsrnamespace": 6, "gsrlimit": 30,
             "prop": "imageinfo", "iiprop": "url|extmetadata|mime", "iiurlwidth": WIDTH})
    out = []
    for p in sorted(d.get("query", {}).get("pages", {}).values(),
                    key=lambda p: p.get("index", 99)):
        ii = p["imageinfo"][0]
        m = ii.get("extmetadata", {})
        lic = clean(m.get("LicenseShortName", {}).get("value"))
        if ii.get("mime") not in ("image/jpeg", "image/png") or not FREE.match(lic or ""):
            continue
        out.append({
            "title": p["title"], "licence": lic,
            "author": clean(m.get("Artist", {}).get("value")) or "unknown",
            "licence_url": clean(m.get("LicenseUrl", {}).get("value")),
            "source": "https://commons.wikimedia.org/wiki/" + urllib.parse.quote(p["title"]),
            "thumb": ii.get("thumburl") or ii["url"],
            "query": term,
        })
        if len(out) >= want:
            break
    return out


def score(cand, words):
    """Prefer a title that shares words with what we asked for, then CC0."""
    title = cand["title"][5:].lower()
    hits = sum(1 for w in words if len(w) > 3 and w in title)
    return (-hits, 0 if cand["licence"].lower().startswith(("cc0", "public")) else 1)


def fetch(term, path):
    cands = candidates(term)
    if not cands:
        return None, []
    words = [w for w in re.split(r"\W+", term.lower()) if w]
    best = sorted(cands, key=lambda c: score(c, words))[0]
    req = urllib.request.Request(best["thumb"], headers={"User-Agent": UA})
    data = urllib.request.urlopen(req, timeout=60).read()
    with open(path, "wb") as fh:
        fh.write(data)
    best["file"] = os.path.relpath(path, HERE)
    best["sha256"] = hashlib.sha256(data).hexdigest()
    best["bytes"] = len(data)
    return best, cands


# What to search for comes from the SPECIFICATION now, not from a table in this
# script. Each record declares `image: {shows: "..."}` -- a plain description of
# the thing -- and the file is named after the record, so this step is a
# deterministic pass over the spec rather than a place where someone has to
# remember what a domain contains.
#
# Two rules a person applies without thinking, which search rank does not: the
# file's own title must contain the head noun of what we asked for, and titles
# naming a drawing, render, engraving, map or a trademark are rejected, because
# a listing shows a photograph and a benchmark should not ship someone's logo.
AVOID = re.compile(r"taco bell|mcdonald|starbucks|michael kors|gopro|nike|adidas|"
                   r"coca.?cola|pepsi|ikea|amazon|apple inc", re.I)
NOT_A_PHOTO = re.compile(r"drawing|illustration|render|wireframe|\b3d\b|icon|logo|clip.?art|"
                         r"diagram|painting|engraving|sketch|cartoon|robot|ai.generated|"
                         r"woodcut|lithograph|watercolou?r|poster|heraldi|coat of arms|"
                         r"\bmap\b|floor ?plan|blueprint", re.I)


def head_noun(shows):
    """The word a matching file's title has to contain."""
    words = [w for w in re.split(r"\W+", shows.lower()) if len(w) > 3]
    return words[-1] if words else (shows or "x")


def acceptable(cand, need):
    title = cand["title"][5:]
    return (re.search(need, title, re.I) and not AVOID.search(title)
            and not NOT_A_PHOTO.search(title) and title.lower().endswith((".jpg", ".jpeg")))


def main(keys):
    sys.path.insert(0, HERE)
    import specload as SL
    manifest = {}
    path = os.path.join(OUT, "credits.json")
    if os.path.exists(path):
        manifest = json.load(open(path))
    for key in keys:
        spec = SL.load(key)
        groups = {g["id"]: g["label"] for g in spec["records"].get("groups", [])}
        d = os.path.join(OUT, key)
        os.makedirs(d, exist_ok=True)
        for rec in spec["records"].get("items", []):
            rid = re.sub(r"[^A-Za-z0-9_.-]", "_", rec["id"])
            dest = os.path.join(d, rid + ".jpg")
            if manifest.get(f"{key}/{rec['id']}") and os.path.exists(dest):
                continue                              # already vendored
            shows = (rec.get("image") or {}).get("shows")
            if not shows:
                continue                     # this record declares no photograph
            need = head_noun(shows)
            got = cands = None
            try:
                cands = candidates(shows, want=12)
                got = next((c for c in cands if acceptable(c, need)), None)
            except Exception as e:           # one refusal must not end the run
                print(f"  {key}/{rec['id']:<18} {type(e).__name__}: {e}")
                time.sleep(20)
                continue
            if got is None:
                print(f"  {key}/{rec['id']:<18} nothing free-licence and photographic "
                      f"for {shows!r}")
                continue
            import urllib.request as _u
            data = _u.urlopen(_u.Request(got["thumb"], headers={"User-Agent": UA}),
                              timeout=60).read()
            with open(dest, "wb") as fh:
                fh.write(data)
            got.update({"file": os.path.relpath(dest, HERE), "query": shows,
                        "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)})
            got["record"] = rec["id"]
            got["record_label"] = rec["label"]
            got["alternatives"] = [{k: c[k] for k in ("title", "licence", "source", "thumb")}
                                   for c in cands
                                   if c["title"] != got["title"] and acceptable(c, need)][:5]
            manifest[f"{key}/{rec['id']}"] = got
            print(f"  {key}/{rec['id']:<18} {got['licence']:<14} {got['title'][5:58]}")
            with open(path, "w") as fh:
                json.dump(manifest, fh, indent=1, sort_keys=True)
            time.sleep(2.5)                           # be a good citizen
    print(f"\n{len(manifest)} images vendored -> {OUT}")


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    main(sys.argv[1:] or ["northwind", "railplan", "tabletop", "gatefold", "carousel"])
