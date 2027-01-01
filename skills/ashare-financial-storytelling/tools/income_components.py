"""Review material unclassified P&L rows without inserting them in the bridge."""

from decimal import Decimal as D
import re

import fin_intake as fi
import statement_extract as sx
from coverage_review import unmapped_review_items
from research_capabilities import pair_ok


def caption(lines, words, previous_y, y, fallback):
    """Read physical caption lines between two monetary rows, retaining indents."""
    parts = []
    bottom = y
    for line in reversed(lines):
        if line["y"] > y + 3 or not line["label"]:
            continue
        if line["y"] <= previous_y or bottom - line["y"] > 22:
            break
        text = fi.squash(line["label"])
        if re.search(r"单位[：:]|利润表|20\d\d年|币种|编制单位", text):
            break
        matches = [w for w in words if w[1] <= line["y"] <= w[3] and text.startswith(w[4])]
        if not matches:
            break
        w = min(matches, key=lambda w: w[0])
        parts.insert(0, dict(text=text, y=line["y"], x=round(w[0], 2)))
        bottom = line["y"]
    raw = "".join(p["text"] for p in parts)
    if not parts or not sx.norm(raw).endswith(fallback):
        return fallback, []
    return raw, parts


def hierarchy(rows):
    """An explicit 其中 opens a group. A sibling must keep the child indent.
    No implicit ancestry through another table, page, or same-level subtotal.
    """
    previous = parent = indent = None
    for row in rows:
        parts = row["parts"]
        if not parts or not previous or previous["page"] != row["page"]:
            parent = indent = None
        elif re.match(r"^其中[：:]", row["raw"]) and previous["parts"]:
            if not parent:
                parent = previous
            indent = parts[-1]["x"] if len(parts) > 1 else None
        elif parent:
            left = parent["parts"][0]["x"]
            if parts[0]["x"] <= left + 2 or (indent is not None and abs(parts[0]["x"] - indent) > 2):
                parent = indent = None
        if parent and row["columns"] == parent["columns"] and row["header"] == parent["header"]:
            yield row, parent
        else:
            parent = None
            yield row, None
        previous = row


def materiality(impact, earnings, parent_move=None, operating=None):
    from analysis_workbook import _rank

    bases = dict(parent=max(map(abs, earnings)), parent_change=abs(earnings[0] - earnings[1]))
    rating = _rank(dict(topic="profit", impact_yuan=str(impact)), bases)
    if operating is not None and operating * (operating - impact) < 0:
        return "REVERSES_OPERATING_CHANGE"
    if parent_move and 2 * abs(impact) >= abs(parent_move):
        return "MAJORITY_OF_PARENT_MOVEMENT"
    if rating["materiality"] == "HIGH":
        return rating.get("materiality_reason", "HIGH_PROFIT_IMPACT")


def parent_proof(ledger, parent, drivers, scale):
    if not parent or not parent["key"] or not parent["label"]:
        return
    key = parent["key"]
    if key not in drivers or not pair_ok(ledger, key):
        return
    values = []
    for suffix, cell in zip(("", "_prior"), parent["cells"]):
        f = ledger["facts"][key + suffix]
        if (
            not cell
            or f["page"] != parent["page"]
            or len(f["source_cells"]) != 1
            or f["scope"] != "consolidated"
            or f["classification"] != "DISCLOSED"
        ):
            return
        src = f["source_cells"][0]
        if (
            src["bbox"] != cell["bbox"]
            or src["printed"] != cell["printed"]
            or D(src["unit_scale"]) != scale
        ):
            raise ValueError("AUTHOR_COMPONENT_PARENT_DRIFT")
        values.append(D(f["yuan"]))
    if values != [sx.value(c["printed"]) * scale for c in parent["cells"]]:
        return  # do not mix normalized cost signs with printed signs
    return dict(
        key=key,
        label=parent["label"],
        parts=parent["parts"],
        cells=parent["cells"],
        values=list(map(str, values)),
        sign=drivers[key],
    )


def discover(doc, ledger):
    from profit_drivers import rank

    items = ledger.get("unmapped_review", {}).get("items", [])
    anchors = {i["id"]: i for i in items if i["statement"] == "is"}
    if not anchors:
        return {}
    rows = []
    result = sx.extract(doc, fi.rows_on_page, fi.squash, income_rows=rows)
    sha = ledger["source"]["original_bytes_sha256"]
    recovered = unmapped_review_items(result["unmapped"], sha)
    ids = {
        (x["physical_page"], x["position_y"]): x["id"] for x in recovered if x["statement"] == "is"
    }
    if set(ids.values()) != anchors.keys():
        raise ValueError("AUTHOR_COMPONENT_SOURCE_DRIFT")
    cache = {}
    stream = []
    for row in rows:
        if row["key"] in ("net_profit", "oci_net"):
            break  # comprehensive income, allocations and EPS are not operating drivers
        page = row["page"]
        if page not in cache:
            cache[page] = fi.rows_on_page(doc[page - 1]), doc[page - 1].get_text("words")
        prev = stream[-1]["y"] if stream and stream[-1]["page"] == page else 0
        row["raw"], row["parts"] = caption(*cache[page], prev, row["y"], row["label"])
        stream.append(row)
    found = {}
    drivers = None
    for row, parent in hierarchy(stream):
        anchor = ids.get((row["page"], round(row["y"], 2)))
        if not anchor:
            continue
        header = row["header"]
        if not header or len({u["scale"] for u in header["units"]}) != 1:
            raise ValueError("AUTHOR_COMPONENT_UNIT " + anchor)
        scale = D(header["units"][0]["scale"])
        cells = row["cells"]
        amounts = [
            sx.value(c["printed"]) * scale if c and re.search(r"\d", c["printed"]) else None
            for c in cells
        ]
        paired = None not in amounts
        if paired and amounts[0] == amounts[1]:
            continue
        if drivers is None:
            drivers = {
                x["terms"][0][0]: x["terms"][0][1] for x in rank(ledger) if len(x["terms"]) == 1
            }
        proof = parent_proof(ledger, parent, drivers, scale) if paired else None
        base = [
            D(ledger["facts"][k + s]["yuan"])
            for k in ("parent_net", "operating_profit")
            for s in ("", "_prior")
            if k + s in ledger["facts"]
        ]
        if len(base) != 4 or not all(pair_ok(ledger, k) for k in ("parent_net", "operating_profit")):
            raise ValueError("AUTHOR_COMPONENT_PROFIT_PAIR")
        op = base[2] - base[3]
        delta = amounts[0] - amounts[1] if paired else None
        effect = parent_change = None
        if proof:
            current, prior = map(D, proof["values"])
            parent_change = (current - prior) * proof["sign"]
            effect = delta * proof["sign"]
        reason = (
            materiality(effect if proof else delta, base[:2], parent_change, op if proof else None)
            if paired
            else "MISSING_COMPARATIVE"
        )
        if not reason:
            continue
        found[anchor] = dict(
            name=sx.norm(row["raw"]),
            statement=row,
            parent=proof,
            values=[str(x) if x is not None else None for x in amounts],
            reason=reason,
            fixed_operating=str(op - effect) if proof else None,
        )
    return found


def match_reason(parts, name, measure):
    """Never join by amounts alone, row order, or a shared label suffix."""
    matched = [x for x in parts.values() if x["name"] == name and x["parent"]]
    if not matched:
        return
    if len(matched) != 1 or "explanation" in matched[0]:
        raise ValueError("AUTHOR_COMPONENT_AMBIGUOUS " + name)
    item = matched[0]
    if (
        measure["kind"] != "flow"
        or measure["scope"] not in ("reported", "consolidated")
        or measure["dates"] != item["dates"]
        or measure["unit"]["printed"] == "%"
        or tuple(map(D, measure["values"])) != tuple(map(D, item["values"]))
    ):
        raise ValueError("AUTHOR_COMPONENT_REASON_DRIFT " + name)
    item["explanation"] = measure


def exhibits(parts, panels, quotes):
    """Drill down *inside* one line. Each residual is conditional on that line alone."""
    scale = D(10**8)

    def fmt(x, signed=False):
        return format(x / scale, "+f" if signed else "f")

    def line(label, a, b):
        return [label, fmt(b), fmt(a), fmt(a - b, True)]

    for anchor, item in parts.items():
        parent = item["parent"]
        name = item["name"]
        page = item["statement"]["page"]
        tag = "detail_" + anchor
        if not parent:
            quotes[tag] = f"第{page}页“{name}”未能核实双期同口径归属，不据此拆解利润变动。"
            continue
        a, b = map(D, item["values"])
        x, y = map(D, parent["values"])
        delta, total = a - b, x - y
        label = parent["label"]
        pages = [page]
        share = ""
        if total and 0 < delta / total <= 1:
            share = f"，占{label}{'降' if total < 0 else '增'}幅的{delta/total:.2%}"
        detail = f"第{page}页，{name}同比变动{fmt(delta, True)}亿元{share}。"
        if "explanation" in item:
            row = item["explanation"]["row"]
            pages.append(row["page"])
            detail += f"公司在第{row['page']}页将该项变动归因于“{row['text'][-1]}”。"
        else:
            detail += "未核实该分项的管理层解释。"
        quotes[tag] = (
            detail + f"只将该项固定在上年同期，{label}同比变动{fmt(total-delta, True)}亿元，"
            f"营业利润同比变动{fmt(D(item['fixed_operating']), True)}亿元。"
        )
        title = label + "分解 · " + name
        if title in panels:
            raise ValueError("AUTHOR_COMPONENT_DUPLICATE " + title)
        item["panel"] = title
        panels[title] = dict(
            title=label + "分解 · 亿元",
            labels=["项目", "上期", "本期", "同比变动"],
            rows=[line(name, a, b), line("其余（差额）", x - a, y - b), line(label + "合计", x, y)],
            pages=sorted(set(pages)),
            axis=[3],
        )
