#!/usr/bin/env python3
"""
images/CREDITS.md: every vendored image, its author, its licence, its source.

    ../.venv/bin/python images_credits.py

Written from images/credits.json, which the vendor step fills in from each
file's own Wikimedia Commons metadata. Nothing here is typed by hand, so the
attribution cannot drift from what was actually downloaded, and the sha256 of
each file is recorded so a reader can confirm the bytes are the ones credited.
"""
import collections
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "images")

HEAD = """# Image credits

Every image in this directory was downloaded from Wikimedia Commons under a
licence that permits redistribution, and is reproduced here unmodified apart
from being resized to {width} px wide.

**How these were chosen.** A script (`vendor_images.py`) searched Commons for a
hand-written term per record, kept only files whose Commons metadata reports a
CC0, public-domain or CC BY licence, and recorded that metadata beside the file.
Share-alike licences were excluded deliberately: resizing is arguably a
derivative work, and the share-alike term would then reach into anything built
from this dataset. A person then reviewed the matches and swapped the ones that
were wrong.

**Why the files are committed rather than fetched.** A build must not depend on
the network, and two machines must render the same pixels -- the benchmark's
floor argument requires the two arms of a pair to be byte-identical, and that
has to hold for a screenshot as well as for the HTML.

**Two limits, stated rather than hidden.** Some records name things that do not
exist -- a play called *Winterlight* has no photograph -- so those listings carry
a representative production shot of the right kind of event, exactly as a real
listing for a new production often does. And a free-licence pool is not a product
catalogue: a few pictures show the right object in the wrong setting rather than
the studio shot a shop would use.

If you are an author listed here and something is wrong, please open an issue:
the file will be replaced.

{count} images, {total_kb} KB.

"""


def main():
    credits = json.load(open(os.path.join(OUT, "credits.json")))
    by_domain = collections.defaultdict(list)
    for key, c in sorted(credits.items()):
        by_domain[key.split("/")[0]].append(c)
    total = sum(c.get("bytes", 0) for c in credits.values())
    lines = [HEAD.format(width=640, count=len(credits), total_kb=total // 1024)]
    lic = collections.Counter(c["licence"] for c in credits.values())
    lines.append("| licence | files |\n|---|---|\n")
    for k, n in lic.most_common():
        lines.append(f"| {k} | {n} |\n")
    for dom, items in sorted(by_domain.items()):
        lines.append(f"\n## {dom}\n\n")
        lines.append("| shown as | file | author | licence | source |\n|---|---|---|---|---|\n")
        for c in items:
            f = os.path.basename(c["file"])
            lines.append(f"| {c['record_label']} | `{f}` | {c['author']} | "
                         f"[{c['licence']}]({c['licence_url']}) | [{c['title'][5:]}]({c['source']}) |\n")
        swapped = [c for c in items if c.get("replaced")]
        if swapped:
            lines.append(f"\n{len(swapped)} of these replaced a first pick that looked wrong "
                         "on inspection.\n")
        lines.append("\n<details><summary>file hashes</summary>\n\n")
        for c in items:
            lines.append(f"- `{os.path.basename(c['file'])}` sha256 `{c['sha256']}`\n")
        lines.append("\n</details>\n")
    path = os.path.join(OUT, "CREDITS.md")
    with open(path, "w") as fh:
        fh.write("".join(lines))
    print(f"{len(credits)} images credited -> {path}")


if __name__ == "__main__":
    main()
