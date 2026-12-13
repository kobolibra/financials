"""SVG chart library implementing the design system (references/09-design-system.md).

Principles baked into the code - not left to taste:
* colour encodes accounting role only: revenue = slate, cost = red,
  profit = green, non-operating inflow = ochre, comparative period = pale;
* every value is labelled directly; no legends where a label fits;
* geometry is linear and honest: zero baseline, no minimum widths, no
  non-linear scales; a 0.3% flow is drawn 0.3% wide and labelled;
* each chart is composed natively for its width: call with width≈880 for
  desktop/print and width≈360 for phones - layouts change, not just scale;
* text never goes below 11px (12px for amounts on phones).
"""
from __future__ import annotations

from decimal import Decimal
from html import escape

FONT = ("'Noto Sans CJK SC','Source Han Sans SC','PingFang SC','Hiragino Sans GB','Microsoft YaHei',"
        "Inter,'Helvetica Neue',Arial,sans-serif")
C = {
    "paper": "#FFFEFB", "ink": "#14313A", "ink2": "#4E6A70", "ink3": "#8A9EA2", "rule": "#E4E1D8",
    "grid": "#EEEBE3", "rev": "#93A5AD", "rev_l": "#D5DEE1", "total": "#23404A",
    "cost": "#CF6A64", "cost_l": "#F2CFCB", "profit": "#1E8A6C", "profit_l": "#BFE2D5",
    "gain": "#C38B35", "gain_l": "#EED9B5", "prior": "#C9D2D5", "accent": "#B4532A",
}


def f(x) -> float:
    return float(x) if x is not None else 0.0


def tw(s: str, size: float) -> float:
    """Approximate rendered text width (Noto Sans CJK metrics)."""
    w = 0.0
    for ch in str(s):
        o = ord(ch)
        if o >= 0x2E80 or ch in "，。：；（）、“”《》—×·→":
            w += 1.0
        elif ch.isdigit():
            w += 0.57
        elif ch.isupper():
            w += 0.64
        elif ch in " .,:;|'!":
            w += 0.3
        elif ch in "%+−-/()":
            w += 0.6 if ch == "%" else 0.45
        else:
            w += 0.54
    return w * size


def T(x, y, s, size=13, fill=None, anchor="start", weight=400, cls="t", extra="", halo=True):
    """Text with a paper-coloured halo so connectors/gridlines never cut through glyphs."""
    h = f' stroke="{C["paper"]}" stroke-width="3" stroke-linejoin="round" paint-order="stroke"' if halo else ""
    return (f'<text class="{cls}" x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill or C["ink"]}" '
            f'text-anchor="{anchor}" font-weight="{weight}"{h}{extra}>{escape(str(s))}</text>')


def R(x, y, w, h, fill, extra=""):
    if w < 0:
        x, w = x + w, -w
    return f'<rect x="{x:.2f}" y="{y:.2f}" width="{max(w, 0):.2f}" height="{max(h, 0):.2f}" fill="{fill}"{extra}/>'


def L(x1, y1, x2, y2, stroke=None, sw=1, dash=None):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    return (f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{stroke or C["rule"]}" '
            f'stroke-width="{sw}"{d}/>')


def svg(w, h, body, label="chart", cid=""):
    # draw marks first and all text last, so labels are never covered by ribbons/bars
    body = [b for b in body if not b.startswith("<text")] + [b for b in body if b.startswith("<text")]
    return (f'<svg xmlns="http://www.w3.org/2000/svg" class="chart" data-chart="{escape(cid)}" '
            f'viewBox="0 0 {w:.0f} {h:.0f}" width="{w:.0f}" height="{h:.0f}" role="img" '
            f'aria-label="{escape(label)}" font-family="{FONT}" style="font-variant-numeric:tabular-nums">'
            f'{"".join(body)}</svg>')


def wrap(s: str, size: float, maxw: float, max_lines=2):
    """Greedy wrap for CJK/latin mixed labels."""
    if tw(s, size) <= maxw:
        return [s]
    lines, cur = [], ""
    tokens = list(s) if any(ord(c) > 0x2E80 for c in s) else s.split(" ")
    sep = "" if any(ord(c) > 0x2E80 for c in s) else " "
    for tok in tokens:
        cand = (cur + sep + tok) if cur else tok
        if tw(cand, size) > maxw and cur:
            lines.append(cur)
            cur = tok
        else:
            cur = cand
    lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1][:-1] + "…"
    return lines


# =================================================================== waterfall
def waterfall(rows, width, fmtv, title="", cid="waterfall"):
    """Signed bridge. rows: [{label, value, kind: 'total'|'delta', note?}]

    'total' rows are drawn from zero (checkpoints); 'delta' rows float from the
    running cumulative.  Positive = green, negative = red, totals = ink.
    """
    mobile = width < 560
    pad_l = 0 if mobile else min(width * 0.40, max(tw(r["label"], 13) for r in rows) + 18)
    val_w = 92 if mobile else 108
    plot_x0 = 12 if mobile else pad_l
    plot_x1 = width - val_w
    row_h = 44 if mobile else 34
    top = 14
    # domain
    cum, lo, hi = Decimal(0), Decimal(0), Decimal(0)
    spans = []
    for r in rows:
        v = Decimal(r["value"])
        if r.get("kind") == "total":
            a, b = Decimal(0), v
            cum = v
        else:
            a, b = cum, cum + v
            cum = cum + v
        spans.append((a, b))
        lo, hi = min(lo, a, b), max(hi, a, b)
    rng = f(hi - lo) or 1.0
    sx = lambda v: plot_x0 + (f(v) - f(lo)) / rng * (plot_x1 - plot_x0)  # noqa: E731
    body = []
    h = top + row_h * len(rows) + 10
    zx = sx(0)
    body.append(L(zx, top - 4, zx, h - 6, C["ink3"], 1))
    prev_end = None
    for i, (r, (a, b)) in enumerate(zip(rows, spans)):
        y = top + i * row_h
        bar_y = y + (22 if mobile else 7)
        bar_h = 14 if mobile else 16
        v = Decimal(r["value"])
        if r.get("color"):
            col = C.get(r["color"], r["color"])
        elif r.get("kind") == "total":
            col = C["total"] if v >= 0 else C["cost"]
        else:
            col = C["profit"] if v >= 0 else C["cost"]
        x1, x2 = sx(a), sx(b)
        if prev_end is not None:
            body.append(L(prev_end, bar_y - (row_h - bar_h) + 2, prev_end, bar_y, C["ink3"], 0.8, "2 2"))
        body.append(R(min(x1, x2), bar_y, abs(x2 - x1), bar_h, col))
        prev_end = x2
        lab_y = y + 15 if mobile else bar_y + bar_h - 3
        weight = 600 if r.get("kind") == "total" else 400
        if mobile:
            lab = r["label"] if tw(r["label"], 13) <= width - 24 else wrap(r["label"], 13, width - 24, 1)[0]
            body.append(T(12, lab_y, lab, 13, C["ink"], weight=weight))
        else:
            lines = wrap(r["label"], 13, pad_l - 18, 2)
            if len(lines) == 1:
                body.append(T(pad_l - 14, lab_y, lines[0], 13, C["ink"], "end", weight))
            else:
                body.append(T(pad_l - 14, lab_y - 7, lines[0], 12, C["ink"], "end", weight))
                body.append(T(pad_l - 14, lab_y + 7, lines[1], 12, C["ink"], "end", weight))
        vt = fmtv(v, r.get("kind") != "total")
        body.append(T(width - 4, (bar_y + bar_h - 3), vt, 13,
                      col if r.get("kind") != "total" else C["ink"], "end", 600))
        if r.get("note") and not mobile:
            pass
    return svg(width, h, body, title, cid)


# ================================================================ paired bars
def paired_bars(rows, width, fmtv, labels=("本期", "上年同期"), title="", cid="paired", lang="zh"):
    """Two-period comparison on one zero axis. rows: [{label, cur, prior, change_text?}]"""
    mobile = width < 560
    lab_w = 0 if mobile else min(width * 0.34, max(tw(r["label"], 13) for r in rows) + 16)
    chg_w = 74 if mobile else 96
    x0 = 12 if mobile else lab_w
    x1 = width - chg_w - (64 if mobile else 84)
    vals = [f(r.get("cur")) for r in rows] + [f(r.get("prior")) for r in rows]
    lo, hi = min(0, *vals), max(0, *vals)
    rng = (hi - lo) or 1
    sx = lambda v: x0 + (f(v) - lo) / rng * (x1 - x0)  # noqa: E731
    row_h = 62 if mobile else 46
    top = 30
    h = top + row_h * len(rows) + 6
    body = [T(x0, 16, f"■ {labels[0]}", 12, C["total"], weight=600),
            T(x0 + tw(f"■ {labels[0]}", 12) + 16, 16, f"■ {labels[1]}", 12, C["ink3"])]
    body.append(T(width - 4, 16, "同比" if lang == "zh" else "YoY", 12, C["ink2"], "end"))
    zx = sx(0)
    for i, r in enumerate(rows):
        y = top + i * row_h
        by = y + (22 if mobile else 6)
        if mobile:
            body.append(T(12, y + 14, r["label"], 13, C["ink"], weight=600))
        else:
            lines = wrap(r["label"], 13, lab_w - 16, 2)
            for li, ln in enumerate(lines):
                body.append(T(lab_w - 12, by + 19 + (li - (len(lines) - 1) / 2) * 15, ln, 13, C["ink"], "end", 600))
        for j, (key, col, hh) in enumerate((("prior", C["prior"], 11), ("cur", C["total"], 15))):
            v = r.get(key)
            if v is None:
                continue
            yy = by + (0 if j == 0 else 13)
            xa, xb = zx, sx(v)
            body.append(R(min(xa, xb), yy, abs(xb - xa), hh, col))
            tx = max(xa, xb) + 6
            body.append(T(tx, yy + hh - 2, fmtv(Decimal(v)), 12 if j == 0 else 13,
                          C["ink3"] if j == 0 else C["ink"], weight=400 if j == 0 else 600))
        ct = r.get("change_text")
        if ct:
            col = C["profit"] if r.get("good") else C["cost"] if r.get("good") is False else C["ink2"]
            body.append(T(width - 4, by + 24, ct, 13, col, "end", 600))
    body.insert(0, L(zx, top - 2, zx, h - 4, C["ink3"]))
    return svg(width, h, body, title, cid)


# =================================================================== dumbbell
def dumbbell(rows, width, title="", cid="dumbbell", labels=("本期", "上年同期")):
    """Ratio changes. rows: [{label, cur, prior, higher_is}] values as fractions."""
    mobile = width < 560
    lab_w = 0 if mobile else min(190, max(tw(r["label"], 13) for r in rows) + 16)
    chg_w = 70 if mobile else 86
    x0 = (14 if mobile else lab_w + 10)
    x1 = width - chg_w - 20
    vals = [f(v) for r in rows for v in (r.get("cur"), r.get("prior")) if v is not None]
    lo, hi = min(0, min(vals)), max(vals)
    pad = (hi - lo) * 0.06 or 0.01
    hi += pad
    sx = lambda v: x0 + (f(v) - lo) / ((hi - lo) or 1) * (x1 - x0)  # noqa: E731
    row_h = 68 if mobile else 42
    top = 32
    h = top + row_h * len(rows) + 26
    body = []
    # legend
    body.append(f'<circle cx="{x0 + 5}" cy="12" r="5" fill="{C["paper"]}" stroke="{C["ink2"]}" stroke-width="1.6"/>')
    body.append(T(x0 + 15, 16, labels[1], 12, C["ink2"]))
    lx = x0 + 15 + tw(labels[1], 12) + 18
    body.append(f'<circle cx="{lx}" cy="12" r="5" fill="{C["total"]}"/>')
    body.append(T(lx + 10, 16, labels[0], 12, C["ink2"]))
    body.append(T(width - 4, 16, "变化" if labels[0] == "本期" else "Change", 12, C["ink2"], "end"))
    # gridlines at nice pct steps
    step = 0.05 if hi - lo <= 0.4 else 0.1 if hi - lo <= 0.8 else 0.2
    g = 0.0
    while g <= hi + 1e-9:
        if g >= lo:
            gx = sx(g)
            body.append(L(gx, top - 4, gx, h - 18, C["grid"]))
            body.append(T(gx, h - 4, f"{g * 100:.0f}%", 11, C["ink3"], "middle"))
        g += step
    for i, r in enumerate(rows):
        y = top + i * row_h
        cy = y + (44 if mobile else 18)
        cur, pri = r.get("cur"), r.get("prior")
        if mobile:
            body.append(T(14, y + 14, r["label"], 13, C["ink"], weight=600))
        else:
            body.append(T(lab_w - 6, cy + 4.5, r["label"], 13, C["ink"], "end", 600))
        if cur is None:
            continue
        better = None
        if pri is not None:
            up = cur > pri
            hib = r.get("higher_is", "better")
            better = None if hib == "neutral" or cur == pri else (up if hib == "better" else not up)
            col = C["profit"] if better else C["cost"] if better is False else C["ink3"]
            body.append(L(sx(pri), cy, sx(cur), cy, col, 3))
            body.append(f'<circle cx="{sx(pri):.1f}" cy="{cy}" r="5.5" fill="{C["paper"]}" stroke="{C["ink2"]}" stroke-width="1.6"/>')
        body.append(f'<circle cx="{sx(cur):.1f}" cy="{cy}" r="6" fill="{C["total"]}"/>')
        # value labels: current above its dot, prior below (no collisions)
        body.append(T(sx(cur), cy - 10, f"{f(cur) * 100:.1f}%", 12, C["ink"], "middle", 600))
        if pri is not None:
            body.append(T(sx(pri), cy + 18, f"{f(pri) * 100:.1f}%", 11, C["ink3"], "middle"))
            d = (f(cur) - f(pri)) * 100
            col = C["profit"] if better else C["cost"] if better is False else C["ink2"]
            sign = "+" if d > 0 else "−" if d < 0 else ""
            body.append(T(width - 4, cy + 4.5, f"{sign}{abs(d):.1f}pp", 13, col, "end", 600))
    return svg(width, h, body, title, cid)


# ============================================================ diverging delta
def delta_bars(rows, width, fmtv, title="", cid="delta", lang="zh"):
    """Balance changes: rows [{label, delta, open, close, cash_effect}] -
    red = absorbs cash (asset up / liability down), green = releases cash."""
    mobile = width < 560
    lab_w = 0 if mobile else min(170, max(tw(r["label"], 13) for r in rows) + 16)
    oc_w = 0 if mobile else 170
    x0 = 12 if mobile else lab_w
    x1 = width - oc_w - (8 if mobile else 16)
    vals = [f(r["cash_effect"]) for r in rows]
    m = max(abs(v) for v in vals) or 1
    lo, hi = (min(0, min(vals)), max(0, max(vals)))
    lab_room = 86
    sx = lambda v: x0 + lab_room + (f(v) - lo) / ((hi - lo) or 1) * (x1 - x0 - 2 * lab_room)  # noqa: E731
    row_h = 52 if mobile else 34
    top = 30
    h = top + row_h * len(rows) + 6
    leg_use = "占用现金" if lang == "zh" else "Absorbs cash"
    leg_src = "释放现金" if lang == "zh" else "Releases cash"
    body = [R(x0, 6, 10, 10, C["cost"]), T(x0 + 14, 15, leg_use, 12, C["ink2"]),
            R(x0 + 30 + tw(leg_use, 12), 6, 10, 10, C["profit"]),
            T(x0 + 44 + tw(leg_use, 12), 15, leg_src, 12, C["ink2"])]
    if not mobile:
        body.append(T(width - 4, 15, "期初 → 期末" if lang == "zh" else "Open → close", 12, C["ink2"], "end"))
    zx = sx(0)
    body.append(L(zx, top - 2, zx, h - 4, C["ink3"]))
    for i, r in enumerate(rows):
        y = top + i * row_h
        by = y + (24 if mobile else 8)
        v = f(r["cash_effect"])
        col = C["profit"] if v >= 0 else C["cost"]
        if mobile:
            body.append(T(12, y + 14, r["label"], 13, C["ink"], weight=600))
            body.append(T(width - 4, y + 14, f"{fmtv(r['open'], False, False)} → {fmtv(r['close'], False, False)}", 11, C["ink3"], "end"))
        else:
            body.append(T(lab_w - 12, by + 13, r["label"], 13, C["ink"], "end", 600))
            body.append(T(width - 4, by + 13, f"{fmtv(r['open'], False, False)} → {fmtv(r['close'], False, False)}", 12, C["ink3"], "end"))
        xa, xb = zx, sx(v)
        body.append(R(min(xa, xb), by, abs(xb - xa), 17, col))
        txt = fmtv(Decimal(r["delta"]), True)
        if v >= 0:
            body.append(T(xb + 6, by + 13, txt, 12, col, "start", 600))
        else:
            body.append(T(xb - 6, by + 13, txt, 12, col, "end", 600))
    return svg(width, h, body, title, cid)


# ============================================================== composition
def stacked_bars(periods, width, fmtv, title="", cid="stacked", palette=None):
    """100% stacked bars per period. periods: [{label, parts:[{name, value}]}]"""
    mobile = width < 560
    names = []
    for p in periods:
        for x in p["parts"]:
            if x["name"] not in names:
                names.append(x["name"])
    pal = palette or ["#23404A", "#5C7F88", "#93A5AD", "#C3CED2", "#C38B35", "#E2C79A", "#8E6F9E", "#D7CBE0"]
    colmap = {n: pal[i % len(pal)] for i, n in enumerate(names)}
    lab_w = 0 if mobile else 92
    x0, x1 = (12 if mobile else lab_w), width - 8
    bar_h = 30
    row_h = 70 if mobile else 54
    top = 8
    body = []
    for i, p in enumerate(periods):
        y = top + i * row_h
        tot = sum(f(x["value"]) for x in p["parts"]) or 1
        if mobile:
            body.append(T(12, y + 13, p["label"], 13, C["ink"], weight=600))
            by = y + 20
        else:
            by = y + 6
            body.append(T(lab_w - 10, by + 20, p["label"], 13, C["ink"], "end", 600))
        x = x0
        for part in p["parts"]:
            w = f(part["value"]) / tot * (x1 - x0)
            body.append(R(x, by, w, bar_h, colmap[part["name"]], ' stroke="#FFFEFB" stroke-width="1"'))
            share = f(part["value"]) / tot * 100
            txt = f"{share:.0f}%"
            dark = colmap[part["name"]] in ("#23404A", "#5C7F88", "#8E6F9E")
            if w > tw(txt, 12) + 8:
                body.append(T(x + w / 2, by + 20, txt, 12, "#FFFFFF" if dark else C["ink"], "middle", 600, halo=False))
            x += w
    # legend (wraps)
    ly = top + len(periods) * row_h + 6
    lx = x0
    for n in names:
        wv = tw(n, 12) + 26
        if lx + wv > width - 4:
            lx = x0
            ly += 20
        body.append(R(lx, ly - 10, 11, 11, colmap[n]))
        body.append(T(lx + 16, ly, n, 12, C["ink2"]))
        lx += wv
    return svg(width, ly + 10, body, title, cid)


# ============================================================ balance blocks
def balance_blocks(cols, width, fmtv, title="", cid="balance", lang="zh"):
    """Balance-sheet structure: cols = [{title, total, blocks:[{name, value, role}]}]
    Rendered as proportional stacked columns (e.g. assets | liabilities+equity)."""
    mobile = width < 560
    n = len(cols)
    gap = 18 if mobile else 30
    lab_w = (width - gap * (n - 1)) / n
    col_w = 56 if mobile else 78
    H = 360 if mobile else 380
    top = 44
    maxv = max(f(c["total"]) for c in cols) or 1
    body = []
    rc = {"cash": "#23404A", "recv": "#5C7F88", "inv": "#93A5AD", "fixed": "#C3CED2", "other_a": "#E2E7E8",
          "debt": C["cost"], "pay": "#E39C95", "other_l": "#F2CFCB", "mi": "#BFE2D5", "eq": C["profit"]}
    for i, c in enumerate(cols):
        x = i * (lab_w + gap)
        cx = x + (0 if i % 2 == 0 or mobile else lab_w - col_w)
        if not mobile and i % 2 == 0:
            cx = x + lab_w - col_w
        elif not mobile:
            cx = x
        else:
            cx = x
        body.append(T(cx if (mobile or i % 2) else cx + col_w, 18, c["title"], 13, C["ink"],
                      "start" if (mobile or i % 2) else "end", 700))
        body.append(T(cx if (mobile or i % 2) else cx + col_w, 34, fmtv(c["total"]), 12, C["ink2"],
                      "start" if (mobile or i % 2) else "end"))
        colh = f(c["total"]) / maxv * H
        y = top
        labels = []
        for b in c["blocks"]:
            hh = f(b["value"]) / maxv * H
            body.append(R(cx, y, col_w, hh, rc.get(b.get("role"), "#C3CED2"), ' stroke="#FFFEFB" stroke-width="1"'))
            labels.append((y + hh / 2, b, hh))
            y += hh
        # labels beside the column with collision avoidance
        min_gap = 30
        placed = []
        for cy, b, hh in labels:
            yy = max(cy, (placed[-1] + min_gap) if placed else top + 8)
            placed.append(yy)
        over = placed[-1] - (top + colh) if placed else 0
        if over > 0:
            placed = [p - over for p in placed]
            for k in range(1, len(placed)):
                if placed[k] - placed[k - 1] < min_gap:
                    placed[k] = placed[k - 1] + min_gap
        right = mobile or i % 2 == 1
        tx = cx + col_w + 10 if right else cx - 10
        anchor = "start" if right else "end"
        for (cy, b, hh), yy in zip(labels, placed):
            share = f(b["value"]) / f(c["total"]) * 100 if f(c["total"]) else 0
            if abs(yy - cy) > 2:
                lx = cx + col_w if right else cx
                body.append(f'<path d="M{lx:.1f},{cy:.1f} L{tx + (-4 if right else 4):.1f},{yy - 4:.1f}" stroke="{C["ink3"]}" stroke-width="0.8" fill="none"/>')
            body.append(T(tx, yy - 4, b["name"], 12, C["ink"], anchor, 600))
            body.append(T(tx, yy + 11, f"{fmtv(b['value'], False, False)}  {share:.0f}%", 11, C["ink2"], anchor))
    return svg(width, top + H + 10, body, title, cid)


# =============================================================== sankey
def _ribbon(x0, y0a, y0b, x1, y1a, y1b, fill, op=0.55):
    mx = (x0 + x1) / 2
    d = (f"M{x0:.2f},{y0a:.2f} C{mx:.2f},{y0a:.2f} {mx:.2f},{y1a:.2f} {x1:.2f},{y1a:.2f} "
         f"L{x1:.2f},{y1b:.2f} C{mx:.2f},{y1b:.2f} {mx:.2f},{y0b:.2f} {x0:.2f},{y0b:.2f} Z")
    return f'<path class="ribbon" d="{d}" fill="{fill}" fill-opacity="{op}"/>'


def _spread(items, min_gap, y_min):
    """Place leaf nodes top→down so that each label block gets ``min_gap`` px.
    items: [(height_px)] → list of top y. Geometry of each node stays linear."""
    ys, prev_c, prev_bottom = [], None, y_min
    for h in items:
        top = prev_bottom + 8 if prev_c is not None else y_min
        if prev_c is not None:
            top = max(top, prev_c + min_gap - h / 2)
        ys.append(top)
        prev_c, prev_bottom = top + h / 2, top + max(h, 1)
    return ys


def profit_sankey(spec, width, fmtv, pct, title="", cid="sankey", lang="zh"):
    """Income flow: [segments] → revenue → GP/COGS → OP/opex(+gains) → NI parent/tax/NCI.

    spec = {segments:[{name, value, sub}], revenue:{name, value, sub}, cogs, gross:{name, value, sub},
            opex:[{name, value, sub}], gains:{name, value}|None, op:{name, value, sub},
            below:[{name, value, sub}], below_gain:{name, value}|None, final:{name, value, sub, sub2}}

    Layout rules (references/09-design-system.md §Sankey):
    * one linear scale for every node and ribbon - no minimum widths;
    * profit nodes form the top spine, costs peel off downwards, outflow ports are
      ordered by target position so ribbons never cross;
    * positive non-operating items (gains) enter the profit node from ABOVE, so
      they never cross the cost ribbons that leave from below;
    * profit labels sit above their node (name / amount / two short sub-lines);
      cost-leaf labels sit to the right, spaced by ``_spread``.
    Legality (positive flows only) is enforced by exhibits.profit_flow.
    """
    rev = f(spec["revenue"]["value"])
    segs = spec.get("segments") or []
    has_seg = len(segs) >= 2
    W = width
    nw = 12
    H = 330
    k = H / rev
    seg_lab = max([tw(s["name"], 13) for s in segs] + [tw(s.get("sub", ""), 11) for s in segs]) + 14 if has_seg else 0
    left = 8 + seg_lab
    right = 176
    usable = W - left - right - nw
    cols = [0.0, 0.25, 0.50, 0.75, 1.0] if has_seg else [None, 0.0, 0.33, 0.66, 1.0]
    X = [None if c is None else left + c * usable for c in cols]
    body = []

    def node(x, y, h, col):
        body.append(R(x, y, nw, max(h, 0.8), col))

    def head(x, y_node, name, value, subs, col, anchor="middle"):
        """Label block above a node: name, amount, up to two sub-lines (bottom-aligned)."""
        lines = [(name, 13, 700, col), (value, 15, 700, col)] + [(s_, 11, 400, C["ink2"]) for s_ in subs if s_]
        y = y_node - 8 - sum(sz + 4 for _, sz, _, _ in lines[1:])
        for txt, sz, wt, cl in lines:
            body.append(T(x, y, txt, sz, cl, anchor, wt))
            y += sz + 4
        return y_node - 8 - sum(sz + 4 for _, sz, _, _ in lines) - 4  # top of block

    def leaf_label(x, cy, name, value_txt, col):
        body.append(T(x, cy - 1, name, 12, col, "start", 600))
        body.append(T(x, cy + 14, value_txt, 11, C["ink2"]))

    gains = spec.get("gains")
    gv = f(gains["value"]) if gains else 0.0
    bg = spec.get("below_gain")
    bgv = f(bg["value"]) if bg else 0.0
    small_bg = bg is not None and bgv < rev * 0.005   # immaterial: annotate, no ribbon
    top = 74 + (max(gv, 0 if small_bg else bgv) * k + 26 if (gv or (bgv and not small_bg)) else 0)
    # ---- spine y positions
    rev_y = top + 16
    gp = f(spec["gross"]["value"])
    cg = f(spec["cogs"]["value"])
    opv = f(spec["op"]["value"])
    fv = f(spec["final"]["value"])
    gp_y = rev_y
    op_y = gp_y
    fin_y = op_y
    # ---- segments
    seg_bottom = 0
    if has_seg:
        gap = 16
        tot = rev * k + gap * (len(segs) - 1)
        y = rev_y + rev * k / 2 - tot / 2
        y = max(y, top - 30)
        cum = rev_y
        for s_ in segs:
            hh = f(s_["value"]) * k
            node(X[0], y, hh, C["rev"])
            body.append(_ribbon(X[0] + nw, y, y + hh, X[1], cum, cum + hh, C["rev"], 0.32))
            cy = y + hh / 2
            body.append(T(X[0] - 8, cy + 1, s_["name"], 13, C["ink"], "end", 600))
            if s_.get("sub"):
                body.append(T(X[0] - 8, cy + 16, s_["sub"], 11, C["ink2"], "end"))
            cum += hh
            y += hh + gap
        seg_bottom = y
    node(X[1], rev_y, rev * k, C["total"])
    head(X[1] + nw / 2, rev_y, spec["revenue"].get("name", "营业收入"), fmtv(spec["revenue"]["value"]),
         [spec["revenue"].get("sub", "")], C["ink"])
    # ---- gross profit / cogs
    node(X[2], gp_y, gp * k, C["profit"])
    cg_y = gp_y + gp * k + 28
    node(X[2], cg_y, cg * k, C["cost"])
    body.append(_ribbon(X[1] + nw, rev_y, rev_y + gp * k, X[2], gp_y, gp_y + gp * k, C["profit"]))
    body.append(_ribbon(X[1] + nw, rev_y + gp * k, rev_y + rev * k, X[2], cg_y, cg_y + cg * k, C["cost"]))
    gsub = spec["gross"].get("sub", "")
    head(X[2] + nw / 2, gp_y, spec["gross"].get("name", "毛利"), fmtv(spec["gross"]["value"]),
         gsub.split("  ") if gsub else [], C["profit"])
    leaf_label(X[2] + nw + 8, cg_y + cg * k / 2, spec["cogs"].get("name", "营业成本"),
               fmtv(spec["cogs"]["value"], False, False) + ("  " + spec["cogs"].get("sub", "") if spec["cogs"].get("sub") else ""),
               C["cost"])
    # ---- operating profit: gains enter on top, GP portion below them
    op_from_gp = opv - gv
    node(X[3], op_y, opv * k, C["profit"])
    body.append(_ribbon(X[2] + nw, gp_y, gp_y + op_from_gp * k, X[3], op_y + gv * k, op_y + opv * k, C["profit"]))
    osub = spec["op"].get("sub", "")
    op_head_top = head(X[3], op_y, spec["op"].get("name", "营业利润"), fmtv(spec["op"]["value"]),
                       osub.split("  ") if osub else [], C["profit"], "start")
    if gains and gv > 0:
        gx = X[2] + nw + (X[3] - X[2] - nw) * 0.42
        gy = op_head_top - gv * k - 6
        gy = min(gy, top - gv * k - 8)
        body.append(R(gx, gy, 8, max(gv * k, 0.8), C["gain"]))
        body.append(_ribbon(gx + 8, gy, gy + gv * k, X[3], op_y, op_y + gv * k, C["gain"], 0.6))
        body.append(T(gx - 6, gy + gv * k / 2 - 1, gains.get("name", "加：其他收益等"), 11, C["gain"], "end", 600))
        body.append(T(gx - 6, gy + gv * k / 2 + 13, fmtv(gains["value"], False, False), 11, C["gain"], "end", 600))
    # below-the-line leaves (col4) are laid out first: col3 cost leaves start beneath
    # their ribbons, so no ribbon ever crosses a cost-leaf label
    below = spec.get("below", [])
    hs2 = [f(lf["value"]) * k for lf in below]
    ys2 = _spread(hs2, 34, fin_y + fv * k + 26)
    below_bottom = (ys2[-1] + hs2[-1] + 24) if below else 0
    # cost leaves below OP
    leaves = spec.get("opex", [])
    hs = [f(lf["value"]) * k for lf in leaves]
    ys = _spread(hs, 34, max(op_y + opv * k + 30, (ys2[-1] + max(hs2[-1], 1) + 14) if below else 0))
    src = gp_y + op_from_gp * k
    for lf, hh, ly in zip(leaves, hs, ys):
        node(X[3], ly, hh, C["cost"])
        body.append(_ribbon(X[2] + nw, src, src + hh, X[3], ly, ly + hh, C["cost"], 0.42))
        leaf_label(X[3] + nw + 8, ly + hh / 2, lf["name"],
                   fmtv(lf["value"], False, False) + (" · " + lf.get("sub", "") if lf.get("sub") else ""), C["cost"])
        src += hh
    leaves_bottom = (ys[-1] + hs[-1] + 24) if leaves else 0
    # ---- final (attributable profit): below-the-line gains on top
    fin = spec["final"]
    node(X[4], fin_y, fv * k, C["profit"])
    body.append(_ribbon(X[3] + nw, op_y, op_y + (fv - bgv) * k, X[4], fin_y + bgv * k, fin_y + fv * k, C["profit"]))
    subs = [fin.get("sub", ""), fin.get("sub2", "")]
    if small_bg and bgv > 0:
        subs.append(bg.get("name", "") + " " + fmtv(bg["value"], False, False))
    fin_head_top = head(X[4], fin_y, fin.get("name", "归母净利润"), fmtv(fin["value"]),
                        subs, C["profit"], "start")
    if bg and bgv > 0 and not small_bg:
        bx = X[3] + nw + (X[4] - X[3] - nw) * 0.42
        by_ = min(fin_head_top, op_head_top) - bgv * k - 6
        body.append(R(bx, by_, 8, max(bgv * k, 0.8), C["gain"]))
        body.append(_ribbon(bx + 8, by_, by_ + bgv * k, X[4], fin_y, fin_y + bgv * k, C["gain"], 0.6))
        body.append(T(bx - 6, by_ + bgv * k / 2 - 1, bg.get("name", ""), 11, C["gain"], "end", 600))
        body.append(T(bx - 6, by_ + bgv * k / 2 + 13, fmtv(bg["value"], False, False), 11, C["gain"], "end", 600))
    src = op_y + (fv - bgv) * k
    for lf, hh, ly in zip(below, hs2, ys2):
        node(X[4], ly, hh, C["cost"])
        body.append(_ribbon(X[3] + nw, src, src + hh, X[4], ly, ly + hh, C["cost"], 0.42))
        leaf_label(X[4] + nw + 8, ly + hh / 2, lf["name"],
                   fmtv(lf["value"], False, False) + ("  " + lf.get("sub", "") if lf.get("sub") else ""), C["cost"])
        src += hh
    max_y = max(leaves_bottom, below_bottom, cg_y + cg * k + 24, seg_bottom, rev_y + rev * k + 10)
    # shift everything up if the top margin is larger than needed is not attempted: top is computed
    return svg(W, max_y + 4, body, title, cid)


# ============================================================ segment matrix
def segment_matrix(rows, width, fmtv, title="", cid="segments", lang="zh"):
    """Per-segment economics: revenue bar, YoY, gross-margin bar with prior tick, GP share."""
    mobile = width < 560
    zh = lang == "zh"
    heads = ["收入", "同比", "毛利率（竖线=上年同期）", "毛利占比"] if zh else ["Revenue", "YoY", "Gross margin (tick = prior)", "GP share"]
    maxr = max(f(r["revenue"]) for r in rows) or 1
    sgn = lambda v: ("+" if v >= 0 else "−")  # noqa: E731
    body = []
    if mobile:
        row_h = 108
        top = 4
        for i, r in enumerate(rows):
            y = top + i * row_h
            if i:
                body.append(L(12, y - 6, width - 12, y - 6, C["rule"]))
            body.append(T(12, y + 15, r["name"], 14, C["ink"], weight=700))
            bw = (width - 24) * f(r["revenue"]) / maxr
            body.append(R(12, y + 24, bw, 12, C["rev"]))
            yo = r.get("yoy")
            t1 = f"{heads[0]} {fmtv(r['revenue'])}" + (f"   {heads[1]} {sgn(f(yo))}{abs(f(yo)) * 100:.1f}%" if yo is not None else "")
            body.append(T(12, y + 54, t1, 12, C["ink2"]))
            gm = r.get("gm")
            if gm is not None:
                body.append(R(12, y + 64, width - 24, 8, C["grid"]))
                body.append(R(12, y + 64, (width - 24) * max(0.0, f(gm)), 8, C["profit"]))
                t2 = f"{'毛利率' if zh else 'GM'} {f(gm) * 100:.1f}%"
                if r.get("gm_prior") is not None:
                    px = 12 + (width - 24) * max(0.0, f(r["gm_prior"]))
                    body.append(L(px, y + 60, px, y + 76, C["ink"], 2))
                    d = f(gm) - f(r["gm_prior"])
                    t2 += f"（{sgn(d)}{abs(d) * 100:.1f}pp）"
                if r.get("gp_share") is not None:
                    t2 += f"   {heads[3]} {f(r['gp_share']) * 100:.0f}%"
                body.append(T(12, y + 92, t2, 12, C["ink2"]))
        return svg(width, top + row_h * len(rows) - 4, body, title, cid)
    name_w = min(190, max(tw(r["name"], 13) for r in rows) + 16)
    rev_lab, gm_lab, share_w = 96, 116, 64
    avail = width - name_w - rev_lab - 54 - 28 - gm_lab - share_w
    c1 = name_w
    c1w = avail * 0.5                # revenue bars and margin bars share the free width
    c2 = c1 + c1w + rev_lab + 54     # yoy right edge
    c3 = c2 + 28                     # gm bar start
    c3w = avail * 0.5
    c4 = width - 4
    top = 30
    row_h = 46
    for x, t, a in ((c1, heads[0], "start"), (c2, heads[1], "end"), (c3, heads[2], "start"), (c4, heads[3], "end")):
        body.append(T(x, 14, t, 12, C["ink2"], a, 600))
    body.append(L(0, 22, width, 22, C["rule"]))
    for i, r in enumerate(rows):
        y = top + i * row_h
        body.append(T(name_w - 12, y + 22, r["name"], 13, C["ink"], "end", 600))
        bw = c1w * f(r["revenue"]) / maxr
        body.append(R(c1, y + 8, bw, 18, C["rev"]))
        body.append(T(c1 + bw + 6, y + 22, fmtv(r["revenue"]), 12, C["ink"], weight=600))
        yo = r.get("yoy")
        if yo is not None:
            col = C["profit"] if f(yo) >= 0 else C["cost"]
            body.append(T(c2, y + 22, f"{sgn(f(yo))}{abs(f(yo)) * 100:.1f}%", 13, col, "end", 600))
        else:
            body.append(T(c2, y + 22, "—", 13, C["ink3"], "end"))
        gm = r.get("gm")
        if gm is not None:
            body.append(R(c3, y + 12, c3w, 10, C["grid"]))
            body.append(R(c3, y + 12, c3w * max(0.0, f(gm)), 10, C["profit"]))
            txt = f"{f(gm) * 100:.1f}%"
            if r.get("gm_prior") is not None:
                px = c3 + c3w * max(0.0, f(r["gm_prior"]))
                body.append(L(px, y + 7, px, y + 27, C["ink"], 2))
                d = f(gm) - f(r["gm_prior"])
                txt += f"（{sgn(d)}{abs(d) * 100:.1f}pp）"
            body.append(T(c3 + c3w + 8, y + 21, txt, 12, C["ink"], weight=600))
        if r.get("gp_share") is not None:
            body.append(T(c4, y + 22, f"{f(r['gp_share']) * 100:.0f}%", 13, C["ink"], "end", 600))
        body.append(L(0, y + row_h - 4, width, y + row_h - 4, C["grid"]))
    return svg(width, top + row_h * len(rows), body, title, cid)


# ============================================================ trend columns
def columns(series, width, fmtv, title="", cid="columns", highlight_last=True):
    """Multi-period columns. series: [{label, value, sub?}] in time order."""
    mobile = width < 560
    n = len(series)
    top, bot = 26, 40
    H = 200 if mobile else 230
    vals = [f(s["value"]) for s in series]
    lo, hi = min(0, *vals), max(0, *vals)
    rng = (hi - lo) or 1
    slot = (width - 8) / n
    bw = min(56, slot * 0.6)
    sy = lambda v: top + (hi - f(v)) / rng * H  # noqa: E731
    body = [L(0, sy(0), width, sy(0), C["ink3"])]
    for i, s in enumerate(series):
        cx = 4 + slot * (i + 0.5)
        col = C["total"] if (highlight_last and i == n - 1) or s.get("hl") else C["prior"]
        y0, y1 = sy(0), sy(s["value"])
        body.append(R(cx - bw / 2, min(y0, y1), bw, abs(y1 - y0), col))
        body.append(T(cx, min(y0, y1) - 6, fmtv(Decimal(s["value"]), False, False), 12 if mobile else 13, C["ink"], "middle", 600))
        body.append(T(cx, top + H + 18, s["label"], 12, C["ink2"], "middle"))
        if s.get("sub"):
            body.append(T(cx, top + H + 34, s["sub"], 11, C["profit"] if not str(s["sub"]).startswith("−") else C["cost"], "middle", 600))
    return svg(width, top + H + bot, body, title, cid)


# ============================================================ football field
def football(cases, price, width, fmtv_ps, title="", cid="valuation", lang="zh"):
    """Scenario values per share vs current price. cases: [{name, value_per_share, upside}]"""
    mobile = width < 560
    lab_w = 0 if mobile else 120
    x0, x1 = (12 if mobile else lab_w), width - 90
    vals = [f(c["value_per_share"]) for c in cases] + [f(price)]
    lo, hi = 0, max(vals) * 1.08
    sx = lambda v: x0 + (f(v) - lo) / (hi - lo) * (x1 - x0)  # noqa: E731
    row_h = 54 if mobile else 40
    top = 30
    h = top + row_h * len(cases) + 10
    colmap = {0: C["cost"], 1: C["total"], 2: C["profit"]}
    body = []
    px = sx(price)
    for i, c in enumerate(cases):
        y = top + i * row_h
        by = y + (22 if mobile else 10)
        col = colmap.get(i, C["rev"]) if len(cases) == 3 else C["total"]
        if mobile:
            body.append(T(12, y + 14, c["name"], 13, C["ink"], weight=600))
        else:
            body.append(T(lab_w - 12, by + 14, c["name"], 13, C["ink"], "end", 600))
        body.append(R(x0, by, sx(c["value_per_share"]) - x0, 18, col))
        up = c.get("upside")
        if up is None:
            ut = ""
        elif abs(f(up)) < 0.005:
            ut = "  ≈0%"
        else:
            ut = f"  {'+' if f(up) > 0 else '−'}{abs(f(up)) * 100:.0f}%"
        txt = fmtv_ps(c["value_per_share"]) + ut
        body.append(T(width - 4, by + 14, txt, 13, col, "end", 600))
    body.append(L(px, top - 8, px, h - 4, C["accent"], 1.5, "4 3"))
    body.append(T(px, top - 12, ("现价 " if lang == "zh" else "Price ") + fmtv_ps(price), 12, C["accent"], "middle", 700))
    return svg(width, h, body, title, cid)
