"""Additional signed measures on one shared zero axis, embedded in both exports."""

import re, json
from decimal import Decimal as D
from html import escape


def panel(svg, ledger, fig, mobile):
    from source_publication import amount, ratio_of

    if fig.get("cash_bases") or (
        fig.get("id") == "cash-reinvestment"
        and "cfo_ex_fin" in ledger["facts"]
        and fig.get("signed_panel")
    ):
        validate_cash(ledger, fig)
    spec = fig.get("signed_panel")
    if not spec:
        return svg
    if spec["unit"] == "百分点":
        rows = [
            (
                r["label"],
                ratio_of(ledger, r["num"], r["den"])
                - ratio_of(ledger, r["prior_num"], r["prior_den"]),
                r,
            )
            for r in fig["rows"]
        ]
    else:
        if spec["unit"] != "亿元":
            raise ValueError("SIGNED_UNIT")
        rows = [
            (label, amount(ledger, terms) / D(100000000), terms)
            for label, terms in spec["items"]
        ]
    m = re.search(r'viewBox="0 0 (\d+) (\d+)"', svg)
    width, height = map(int, m.groups())
    step = 52 if mobile else 50
    offset = 61 + step * len(rows)
    zero = width / 2 if mobile else width * 0.54
    half = width * 0.425 if mobile else width * 0.274
    cap = max(abs(v) for _, v, _ in rows) or D(1)
    cap = cap.quantize(D(".01"), rounding="ROUND_CEILING")
    font = 12 if mobile else 16

    def text(x, y, t, anchor="start", color="#203b43"):
        return f'<text x="{x}" y="{y}" font-family="PingFang SC,sans-serif" font-size="{font}" style="font-size:{font}px" font-weight="600" text-anchor="{anchor}" fill="{color}">{escape(t)}</text>'

    out = [text(15, 18, spec["title"] + " · " + spec["unit"])]
    signs = (-1, 0, 1)
    if max(v for _, v, _ in rows) <= 0:
        zero += half
        half *= 2
        signs = (-1, 0)
    if fig.get("cash_bases"):
        gap = rows[1][1] - rows[0][1]
        reverse = ledger["issuer"].get("cash_basis_version")==2
        out.append(text(width - 15, 18, f"法定−剔除 {-gap:+.2f}" if reverse else f"剔除−法定 {gap:+.2f}", "end"))
        offset += 30
        for j, (label, _, terms) in enumerate(rows):
            change = rows[j][1] - amount(
                ledger, [[k + "_prior", v] for k, v in terms]
            ) / D(100000000)
            out.append(
                text(15 + j * width / 2, offset - 10, f"{label}同比 {change:+.4f}")
            )
    for sign in signs:
        x = zero + sign * half
        out.append(text(x, 40, f"{sign*cap:+.2f}" if sign else "0", "middle"))
        out.append(
            f'<path d="M{x} 46V{61+step*len(rows)-8}" stroke="#98AAA9" stroke-width="{1.5 if not sign else .5}"/>'
        )
    for j, (label, v, terms) in enumerate(rows):
        y = 62 + j * step
        end = zero + float(v / cap) * half
        color = "#137970" if v > 0 else "#bd593e"
        out.extend([text(15, y, label), text(width - 15, y, f"{v:+.2f}", "end", color)])
        y += 15 if mobile else -5
        src = escape(json.dumps(terms, ensure_ascii=False))
        out.append(
            f'<path d="M{zero} {y}H{end}" stroke="{color}" stroke-width="12" data-measure="{v}" data-domain="{cap}" data-span="{half}" data-operands="{src}"/>'
        )
    svg = svg.replace(m[0], f'viewBox="0 0 {width} {height+offset}"', 1)
    j = svg.index(">") + 1
    return (
        svg[:j]
        + "".join(out)
        + f'<g transform="translate(0 {offset})">'
        + svg[j:].replace("</svg>", "</g></svg>")
    )


def cash_effects(ledger):
    from delivery_research import adjusted_cash_terms
    terms=adjusted_cash_terms(ledger)
    if not terms:
        raise ValueError("CASH_BASIS_UNPROVEN")
    def delta(items):
        return items+[[k+"_prior",-s] for k,s in items]
    cap=[["cash_capex",-1]]
    facts=ledger["facts"]
    out_signs={1 if D(facts["op_outflow"+s]["yuan"])<0 else -1 for s in ("","_prior")}
    if len(out_signs)!=1:
        raise ValueError("CASH_OUTFLOW_BASIS")
    statutory=[["op_inflow",1],["op_outflow",out_signs.pop()]]
    for suffix in ("","_prior"):
        if sum(D(facts[k+suffix]["yuan"])*s for k,s in statutory)!=D(facts["cfo"+suffix]["yuan"]):
            raise ValueError("CASH_STATUTORY_MISMATCH")
    rows=[["上期余量",[[k+"_prior",s] for k,s in terms+cap],"start"],
          ["法定经营变化",delta(statutory),"step"],["剔除金融行",delta(terms[1:]),"step"],
          ["购建影响",delta(cap),"step"],
          ["本期余量",terms+cap,"total"]]
    items=[["法定经营",delta([["cfo",1]])],["剔除后经营",delta(terms)],["购建影响",delta(cap)]]
    return dict(family="signed_bridge",rows=rows,adaptive_layout="BRIDGE_LABEL_CLEARANCE_V1",
                eyebrow="剔除金融行后的变动桥",signed_panel=dict(unit="亿元",title="同比贡献",items=items))


def cash_bases(ledger):
    from delivery_research import adjusted_cash_terms

    terms = adjusted_cash_terms(ledger)
    if not terms:
        raise ValueError("CASH_BASIS_UNPROVEN")
    cap = [["cash_capex", -1]]
    items = [["法定合并", [["cfo", 1]] + cap], ["剔除金融行", terms + cap]]
    return dict(
        cash_bases=True,
        change_table=items+([["法定−剔除",[[k,-s] for k,s in terms if k!="cfo"]]]
                            if ledger["issuer"].get("cash_basis_version")==2 else []),
        signed_panel=dict(unit="亿元", title="本期购建后余量", items=items),
    )


def validate_cash(ledger, fig):
    expected = cash_bases(ledger)
    if any(fig.get(k) != v for k, v in expected.items()):
        raise ValueError("CASH_TABLE_INCOMPLETE")
    for _, terms in expected["change_table"]:
        for key, _ in terms:
            if any(key + s not in ledger["facts"] for s in ("", "_prior")):
                raise ValueError("CASH_COLUMN_MISSING")
