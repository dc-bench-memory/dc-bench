#!/usr/bin/env python3
"""
The paper's figures, drawn from result files that already exist.

    ../.venv/bin/python figures.py        -> figures/*.svg  and figures/index.html

  decay.svg      L1 family accuracy against how far back the evidence sits,
                 one line per representation. This is the paper's picture: the
                 information is in the history, and the further back it is the
                 less of it survives compression.
  levels.svg     L1 beside L2 for each representation, with the oracle ceiling
                 and the exact chance baseline drawn in.

No new inference: every number is read from results_core/. SVG by hand rather
than a plotting library, so the figures are text, diff like text, and need no
dependency.
"""
import collections
import html
import json
import os
import sys

from table import DOMAINS, METHODS, scored, chance
from run_v3 import cluster_ci

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "figures")
INK, MUTED, RULE = "#1b1f22", "#6b7280", "#d8dee4"
COLOURS = ["#1f5c4a", "#b4632a", "#12507e", "#8a2f6b", "#5a6672", "#9c2f1f"]
BANDS = [(0, 4), (5, 9), (10, 19), (20, 99)]
BAND_LABEL = ["1–4", "5–9", "10–19", "20+"]


def esc(s):
    return html.escape(str(s))


def frame(w, h, pad, title, xlab, ylab):
    """Axes, gridlines and labels; returns the opening svg and a point mapper."""
    x0, y0, x1, y1 = pad, pad, w - pad // 2, h - pad
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" '
           f'width="{w}" height="{h}" font-family="-apple-system,Segoe UI,Roboto,sans-serif">',
           f'<rect width="{w}" height="{h}" fill="#fff"/>',
           f'<text x="{pad}" y="{pad - 22}" font-size="15" font-weight="600" '
           f'fill="{INK}">{esc(title)}</text>']
    for i in range(6):                       # y gridlines every 0.2
        v = i / 5
        y = y1 - v * (y1 - y0)
        out.append(f'<line x1="{x0}" y1="{y:.1f}" x2="{x1}" y2="{y:.1f}" '
                   f'stroke="{RULE}" stroke-width="1"/>')
        out.append(f'<text x="{x0 - 8}" y="{y + 4:.1f}" font-size="11" '
                   f'text-anchor="end" fill="{MUTED}">{v:.1f}</text>')
    out.append(f'<text x="{pad - 34}" y="{(y0 + y1) / 2:.0f}" font-size="12" fill="{MUTED}" '
               f'transform="rotate(-90 {pad - 34} {(y0 + y1) / 2:.0f})" '
               f'text-anchor="middle">{esc(ylab)}</text>')
    out.append(f'<text x="{(x0 + x1) / 2:.0f}" y="{h - 8}" font-size="12" fill="{MUTED}" '
               f'text-anchor="middle">{esc(xlab)}</text>')
    return out, (x0, y0, x1, y1)


def decay():
    """L1 family accuracy by recall distance, ACTION-family probes only.

    Restricted to the action family on purpose. A world fact is read once,
    during the opening survey, so it is structurally far back AND easy: pooled
    over every probe type the 20+ band comes out 83% facts and the curve rises,
    which says nothing about distance and everything about what is in the band.
    Comparing like with like leaves the effect that is real -- each method
    collapsing at its own window length.
    """
    w, h, pad = 660, 400, 64
    out, (x0, y0, x1, y1) = frame(
        w, h, pad, "What survives, by how far back it sits",
        "steps from the decision back to the last sight of the evidence",
        "L1 family accuracy")
    out.append(f'<text x="{pad}" y="{pad - 6}" font-size="11" fill="{MUTED}">'
               f'skipped step, misclick and failed click; world facts excluded, '
               f'being always far back and always easy</text>')
    n = len(BANDS)
    xs = [x0 + (i + 0.5) * (x1 - x0) / n for i in range(n)]
    for i, lab in enumerate(BAND_LABEL):
        out.append(f'<text x="{xs[i]:.0f}" y="{y1 + 18}" font-size="11" '
                   f'text-anchor="middle" fill="{MUTED}">{lab}</text>')
    drawn, legend = 0, []
    for (key, name), col in zip(METHODS, COLOURS):
        S = [r for d in DOMAINS for r in scored(d, key)]
        S = [r for r in S if "probe_pair" in r and r["p"]["family"] == "action"]
        if not S:
            continue
        pts = []
        for i, (lo, hi) in enumerate(BANDS):
            band = [r for r in S
                    if lo <= (r["p"].get("recall_distance_a") or 0) <= hi]
            c = cluster_ci(band, "probe_pair") if len(band) >= 10 else None
            if c:
                pts.append((xs[i], y1 - c[0] * (y1 - y0), c[0], len(band)))
        if len(pts) < 2:
            continue
        drawn += 1
        path = " ".join(f"{'M' if j == 0 else 'L'}{x:.1f},{y:.1f}"
                        for j, (x, y, _, _) in enumerate(pts))
        out.append(f'<path d="{path}" fill="none" stroke="{col}" stroke-width="2.5"/>')
        for x, y, v, nb in pts:
            out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3.5" fill="{col}"/>')
        legend.append((name.split(" (")[0], col))
    ch = [chance(d, "")[1] for d in DOMAINS]
    ch = [c for c in ch if c]
    if ch:
        y = y1 - (sum(ch) / len(ch)) * (y1 - y0)
        out.append(f'<line x1="{x0}" y1="{y:.1f}" x2="{x1}" y2="{y:.1f}" stroke="{MUTED}" '
                   f'stroke-width="1.5" stroke-dasharray="5 4"/>')
        out.append(f'<text x="{x0 + 6}" y="{y - 6:.0f}" font-size="11" fill="{MUTED}">'
                   f'chance</text>')
    for i, (lab, col) in enumerate(legend):
        ly = y0 + 16 + i * 17
        out.append(f'<line x1="{x1 - 150}" y1="{ly}" x2="{x1 - 130}" y2="{ly}" '
                   f'stroke="{col}" stroke-width="2.5"/>')
        out.append(f'<text x="{x1 - 124}" y="{ly + 4}" font-size="11" fill="{INK}">'
                   f'{esc(lab)}</text>')
    out.append("</svg>")
    return "\n".join(out) if drawn else None


def levels():
    """L1 and L2 side by side per representation, with ceiling and chance."""
    rowsd = []
    for key, name in METHODS:
        S = [r for d in DOMAINS for r in scored(d, key)]
        if not S:
            continue
        l1, l2 = cluster_ci(S, "probe_pair"), cluster_ci(S, "act_pair")
        if l1 or l2:
            rowsd.append((name, l1, l2))
    if not rowsd:
        return None
    w, pad = 660, 64
    h = pad * 2 + 46 * len(rowsd) + 20
    out, (x0, y0, x1, y1) = frame(w, h, pad, "Recoverable, and acted upon",
                                  "family accuracy (both arms correct)", "")
    O = [r for d in DOMAINS for r in scored(d, "")]
    orc = cluster_ci(O, "oracle_pair") if O else None
    if orc:
        x = x0 + orc[0] * (x1 - x0)
        out.append(f'<line x1="{x:.1f}" y1="{y0}" x2="{x:.1f}" y2="{y1}" stroke="{MUTED}" '
                   f'stroke-width="1.5" stroke-dasharray="5 4"/>')
        out.append(f'<text x="{x + 5:.0f}" y="{y0 + 12}" font-size="11" fill="{MUTED}">'
                   f'oracle ceiling</text>')
    for i, (name, l1, l2) in enumerate(rowsd):
        y = y0 + 24 + i * 46
        out.append(f'<text x="{x0 - 8}" y="{y + 4}" font-size="11" text-anchor="end" '
                   f'fill="{INK}">{esc(name.split(" (")[0])}</text>')
        for j, (c, col, lab) in enumerate(((l1, COLOURS[0], "L1"), (l2, COLOURS[1], "L2"))):
            if not c:
                continue
            yy = y + j * 16 - 4
            out.append(f'<line x1="{x0 + c[1] * (x1 - x0):.1f}" y1="{yy}" '
                       f'x2="{x0 + c[2] * (x1 - x0):.1f}" y2="{yy}" stroke="{col}" '
                       f'stroke-width="1.5" opacity=".45"/>')
            out.append(f'<circle cx="{x0 + c[0] * (x1 - x0):.1f}" cy="{yy}" r="4" fill="{col}"/>')
            out.append(f'<text x="{x0 + c[0] * (x1 - x0) + 9:.0f}" y="{yy + 4}" font-size="10" '
                       f'fill="{col}">{lab} {c[0]:.2f}</text>')
    out.append("</svg>")
    return "\n".join(out)


def main():
    os.makedirs(OUT, exist_ok=True)
    made = []
    for name, svg in (("decay", decay()), ("levels", levels())):
        if not svg:
            continue
        p = os.path.join(OUT, f"{name}.svg")
        with open(p, "w") as fh:
            fh.write(svg)
        made.append(f"{name}.svg")
        print(f"wrote figures/{name}.svg")
    with open(os.path.join(OUT, "index.html"), "w") as fh:
        fh.write("<!doctype html><meta charset=utf-8><title>Meridian figures</title>"
                 "<style>body{font:14px/1.5 -apple-system,sans-serif;margin:24px;"
                 "background:#fff}img{display:block;margin:0 0 28px;max-width:100%}</style>"
                 + "".join(f'<img src="{m}" alt="">' for m in made))
    print(f"wrote figures/index.html")


if __name__ == "__main__":
    main()
