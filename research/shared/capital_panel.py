from decimal import Decimal as D
import re


def panel(l, f, mobile, svg):
    if not f.get("capital_panel"):
        return svg
    from source_publication import amount

    (_, a, b), (_, c, d) = f["capital_panel"]
    from comparison_basis import require_pair

    if (a, b, c, d) != (
        "reg_capital_prior",
        "reg_capital",
        "risk_assets_prior",
        "risk_assets",
    ):
        raise ValueError("CAPITAL_OPERANDS")
    for now, old in [(b, a), (d, c)]:
        require_pair(l, now, old)
    for key, date in [
        (a, f["periods"][0]),
        (c, f["periods"][0]),
        (b, f["periods"][1]),
        (d, f["periods"][1]),
    ]:
        r = l["facts"][key]
        if r.get("reporting_basis") != "CONSOLIDATED_REGULATORY":
            raise ValueError("CAPITAL_SCOPE")
        if (r["scope"], r["period"], r["unit"], r["classification"], r["type"]) != (
            "consolidated",
            date,
            "元",
            "DISCLOSED",
            "stock",
        ):
            raise ValueError("CAPITAL_BASIS")
    v = lambda k: amount(l, k)
    rows = [
        ("资本净额", 100 * (v(b) / v(a) - 1)),
        ("风险加权资产", 100 * (v(d) / v(c) - 1)),
        ("上年末", 100 * v(a) / v(c)),
        ("本期末", 100 * v(b) / v(d)),
    ]
    m = re.search('viewBox="0 0 ([0-9.]+) ([0-9.]+)"', svg)
    width, h = map(float, m.groups())
    offset = 305

    def text(x, y, s, anchor="start"):
        return f'<text x="{x}" y="{y}" text-anchor="{anchor}" font-size="{13 if mobile else 18}" font-weight="600" fill="#263F47">{s}</text>'

    out = []
    for j, (name, n) in enumerate(rows):
        cap = 10 if j < 2 else 16
        if not 0 < n <= cap:
            raise ValueError("CAPITAL_DOMAIN")
        top = 138 * (j // 2)
        if not j % 2:
            out.append(
                text(
                    14,
                    top + 22,
                    "较上年末增幅 · 0 至 10%" if not j else "并表资本充足率 · 0 至 16%",
                )
            )
        y = top + 53 + 43 * (j % 2)
        span = width - 30
        out.extend(
            [
                text(14, y, name),
                text(width - 14, y, ("+" if j < 2 else "") + f"{n:.2f}%", "end"),
                f'<path d="M15 {y+14}h{span}" stroke="#e0e8e7" stroke-width="10"/>',
                f'<path d="M15 {y+14}h{span*float(n)/cap}" data-verified-rate="{n}" data-max="{cap}" stroke="{("#218775" if j in (0,2) else "#ba5842")}" stroke-width="10"/>',
            ]
        )
    out.append(text(14, 292, "另列 · 合并账面存贷款（亿元）"))
    svg = svg.replace(m[0], f'viewBox="0 0 {width:g} {h+offset:g}"')
    i = svg.index(">") + 1
    return (
        svg[:i]
        + "".join(out)
        + f'<g transform="translate(0 {offset})">'
        + svg[i:].replace("</svg>", "</g></svg>")
    )
