"""Cross-read operating cash and numbered notes against the consolidated ledger."""

from decimal import Decimal as D
import re

from economic_evidence import delta, amount
from fin_intake import rows_on_page, squash
from statement_extract import AMOUNT, value, header_unit
from table_evidence import aligned


CASH = {
    "经营活动产生的现金流量净额": "cfo",
    "投资活动产生的现金流量净额": "cfi",
    "筹资活动产生的现金流量净额": "cff",
    "现金及现金等价物净增加额": "net_cash_change",
}


def reconcile_cash(main, summary):
    """Signed differences, never a conjectured reclassification."""
    components = ("cfo", "cfi", "cff")
    if sum(main[k] for k in components) + main["cash_fx"] != main["net_cash_change"]:
        raise ValueError("CASH_STATEMENT_CLOSURE")
    diffs = {k: summary[k] - main[k] for k in CASH.values()}
    same_net = diffs["net_cash_change"] == 0 and sum(diffs[k] for k in components) == 0
    return diffs, same_net


def summary_cash(doc, ledger):
    facts = ledger["facts"]
    keys = [*CASH.values(), "cash_fx", "rev"]
    if not all(k + s in facts for k in keys for s in ("", "_prior")):
        return None
    for k in keys:
        delta(ledger, k)
    # The comparison table has separate columns for a wrapped caption,
    # money, percent and narrative. Never search its right-hand explanation for amounts.
    found = []
    for no, pg in enumerate(doc, 1):
        if no >= facts["cfo"]["page"]:
            break
        text = squash(pg.get_text())
        if "主要财务数据同比变动情况" not in text:
            continue
        rows = rows_on_page(pg)
        for i, row in enumerate(rows[:-2]):
            if not squash(row["label"]).endswith("主要财务数据同比变动情况"):
                continue
            unit = header_unit(squash(rows[i + 1]["label"]))
            if not unit or not re.fullmatch(
                "本报告期上年同期同比增减(?:变动原因)?", squash(rows[i + 2]["label"])
            ):
                continue
            words = pg.get_text("words")
            cols = sorted((w for w in words if w[1] <= rows[i + 2]["y"] <= w[3]), key=lambda w: w[0])
            if [w[4] for w in cols[:3]] != ["本报告期", "上年同期", "同比增减"]:
                continue
            block = []
            for line in rows[i + 3 :]:
                if re.search("单位[：:]|母公司|本报告期|合并现金流量表|营业收入构成", line["label"]):
                    break
                if line["numbers"] and len(line["numbers"]) >= 2:
                    block.append(line)
            if not block or block[0]["label"] != "营业收入":
                continue
            boxes = [c["bbox"] for c in block[0]["numbers"][:2]]
            if not all(cols[j][0] < b[2] < cols[j + 1][0] for j, b in enumerate(boxes)):
                continue
            pairs, trace = {}, {}
            for j, line in enumerate(block):
                cells = line["numbers"][:2]
                if not aligned(cells, boxes) or not all(AMOUNT.fullmatch(c["printed"]) for c in cells):
                    break
                y = line["y"]
                top = (block[j - 1]["y"] + y) / 2 if j else rows[i + 2]["y"]
                bottom = (block[j + 1]["y"] + y) / 2 if j + 1 < len(block) else y + (y - top)

                def column(left, right):
                    return squash(
                        "".join(
                            w[4]
                            for w in sorted(words, key=lambda w: (round(w[1]), w[0]))
                            if left <= w[0] and w[2] <= right and top < (w[1] + w[3]) / 2 < bottom
                        )
                    )

                label = column(0, min(b[0] for b in boxes) - 1)
                k = dict(CASH, 营业收入="rev", 财务费用="finance").get(label)
                if not k:
                    continue
                if k in pairs:
                    raise ValueError("SUMMARY_DUPLICATE " + k)
                pairs[k] = [value(c["printed"]) * unit for c in cells]
                trace[k] = dict(label=label, cells=cells)
                if len(cols) > 3 and k in ("finance", "cfo"):
                    trace[k]["explanation"] = column((cols[2][2] + cols[3][0]) / 2, pg.rect.width)
                if k == "net_cash_change":
                    break
            if not set(CASH.values()) <= pairs.keys() or pairs.get("rev") != [
                D(facts["rev" + s]["yuan"]) for s in ("", "_prior")
            ]:
                continue
            lines = []
            for j, s in enumerate(("", "_prior")):
                main = {k: D(facts[k + s]["yuan"]) for k in keys}
                other = {k: v[j] for k, v in pairs.items()}
                diffs, same = reconcile_cash(main, other)
                if any(diffs.values()):
                    changes = "，".join(
                        label + "相差" + f"{diffs[k]:+,.2f}元"
                        for k, label in (
                            ("cfo", "经营"),
                            ("cfi", "投资"),
                            ("cff", "筹资"),
                            ("net_cash_change", "现金净变化"),
                        )
                        if diffs[k]
                    )
                    lines.append(
                        ("上期" if j else "本期") + f"摘要经营净额{other['cfo']:,.2f}元，"
                        f"主表{main['cfo']:,.2f}元。摘要减主表，{changes}。"
                        + (
                            f"三项差额相抵，现金净变化同为{main['net_cash_change']:,.2f}元。"
                            if same
                            else "各项差额或净变化未能对齐。"
                        )
                    )
            pages = sorted({facts[k]["page"] for k in CASH.values()})
            note = (
                f"第{no}页摘要与第{'、'.join(map(str,pages))}页合并现金流量表有差异。"
                + "".join(lines)
                + "正文和同比均按主表，差异原因未核实。"
                if lines
                else ""
            )
            explanation = ""
            if "finance" in pairs and all(
                "finance" + s in facts and D(facts["finance" + s]["yuan"]) == pairs["finance"][j]
                for j, s in enumerate(("", "_prior"))
            ):
                original = trace["finance"].get("explanation", "")
                if "汇兑" in original:
                    explanation = f"第{no}页对财务费用的解释是“{original.rstrip('。')}”。"
            found.append((note, explanation, dict(start=no, end=no, scale=str(unit), rows=trace)))
    if len(found) == 1:
        return found[0]
    if len(found) > 1:
        raise ValueError("AMBIGUOUS_CASH_SUMMARY")


def reported_margin(doc, ledger):
    """Use the printed ratio and its point change. Never infer NIM from flows."""
    period = ledger["issuer"]["fiscal_period"]
    if not period.endswith("H1"):
        return
    years = [ledger["issuer"][k][:4] for k in ("fiscal_period", "comparative_period")]
    found = []
    for no, page in enumerate(doc, 1):
        if no >= ledger["facts"]["nii"]["page"]:
            break
        text = squash(page.get_text())
        if "净息差" not in text or "百分点" not in text:
            continue
        rows = rows_on_page(page)
        for i, r in enumerate(rows):
            label = squash(r["label"])
            change = re.fullmatch(r"净息差(上升|下降)(\d+(?:\.\d+)?)个百分点", label)
            if not change or len(r["numbers"]) < 2:
                continue
            prior = rows[max(0, i - 18) : i]
            if any(re.search(r"母公司|本行单体", x["label"]) for x in prior):
                continue
            year_rows = [n for n, x in enumerate(prior) if [c["printed"] for c in x["numbers"][:2]] == years]
            if len(year_rows) != 1:
                continue
            header = prior[year_rows[0] :]
            band = "".join(x["label"] for x in header)
            if not re.search(r"指标[（(][%％][)）]", band) or not re.search(r"1[-—]6月1[-—]6月", band):
                continue
            cols = header[0]["numbers"][:2]
            cells = r["numbers"][:2]
            if not all(
                yr["bbox"][0] < c["bbox"][2] < right
                for yr, c, right in zip(
                    cols,
                    cells,
                    [cols[1]["bbox"][0], cols[1]["bbox"][2] + (cols[1]["bbox"][2] - cols[0]["bbox"][2])],
                )
            ):
                continue
            now, old = [value(c["printed"]) for c in cells]
            if (now - old) != D(change[2]) * (1 if change[1] == "上升" else -1):
                raise ValueError("BANK_MARGIN_POINT_CONFLICT")
            found.append(
                (
                    f"第{no}页披露净息差从{old}%变为{now}%，{change[1]}{change[2]}个百分点。",
                    dict(start=no, end=no, header=cols, rows=[r]),
                )
            )
    if len(found) == 1:
        return found[0]


def bank_note(doc, ledger, key, title):
    """Match the statement note number, currency declaration, issuer and two full date ranges."""
    facts = ledger["facts"]
    source = facts.get(key, {})
    link = re.search(r"[一二三四五六七八九十]+、(\d+)$", source.get("source_row_label", ""))
    issuer = ledger["issuer"]
    if not link or not source.get("unit_header") or not issuer["fiscal_period"].endswith("H1"):
        return
    name = squash(issuer["name"])
    scale = D(source["source_cells"][0].get("unit_scale", "1"))
    dates = "".join(
        f"自{issuer[k][:4]}年1月1日至{issuer[k][:4]}年6月30日止期间"
        for k in ("fiscal_period", "comparative_period")
    )
    declaration = None
    hits = []
    for no, page in enumerate(doc, 1):
        if no <= source["page"]:
            continue
        text = squash(page.get_text())
        if name + "财务报表附注" in text[:100]:
            declaration = None
            rows = rows_on_page(page)
            for i, row in enumerate(rows):
                if row["label"] == "财务报表附注" and i + 1 < len(rows):
                    u = rows[i + 1]
                    if header_unit(u["label"]) == scale:
                        declaration = dict(page=no, label=u["label"], y=u["y"])
                    break
        if re.search("母公司财务报表附注|本行财务报表主要项目", text):
            break
        if not declaration or name not in text[:80] or link[1] + title not in text or dates not in text:
            continue
        rows = rows_on_page(page)
        for i, r in enumerate(rows):
            if r["label"] != title or [c["printed"] for c in r["numbers"]] != [link[1]]:
                continue
            if not text.split(link[1] + title, 1)[1].removeprefix("注").startswith(dates):
                continue
            groups, items, trace = [], [], []
            boxes = None
            for j in range(i + 1, len(rows)):
                row = rows[j]
                if re.search("母公司|单位[:：]|本行单体", row["label"]):
                    break
                if row["label"] or len(row["numbers"]) < 2:
                    continue
                cells = row["numbers"][-2:]
                if not all(AMOUNT.fullmatch(c["printed"]) for c in cells):
                    break
                if boxes is None:
                    boxes = [c["bbox"] for c in cells]
                if not aligned(cells, boxes):
                    break
                label = rows[j - 1]["label"]
                if not label or row["y"] - rows[j - 1]["y"] > 12:
                    break
                if label.startswith("其中") or (key == "nii" and rows[j - 1]["numbers"]):
                    continue
                values = [value(c["printed"]) * scale for c in cells]
                trace.append(dict(page=no, label=label, cells=cells))
                if label in ("合计", "小计"):
                    if (
                        not items
                        or len({x[0] for x in items}) != len(items)
                        or [sum(x[col] for x in items) for col in (1, 2)] != values
                    ):
                        break
                    groups.append((items, values))
                    items = []
                    if label == "合计" or len(groups) == 2:
                        break
                else:
                    items.append((label, *values))
            required = (
                [("fin_interest_income", 1), ("fin_interest_expense", -1)] if key == "nii" else [(key, 1)]
            )
            if len(groups) != len(required):
                continue
            for (_, totals), (k, sign) in zip(groups, required):
                delta(ledger, k)
                if totals != [sign * D(facts[k + s]["yuan"]) for s in ("", "_prior")]:
                    raise ValueError("BANK_NOTE_TOTAL_CONFLICT " + k)
            hits.append(
                (
                    groups,
                    dict(
                        start=no,
                        end=no,
                        rows=trace,
                        scale=str(scale),
                        declaration=declaration,
                        periods=dates,
                        reference=link[1],
                    ),
                )
            )
    if len(hits) == 1:
        return hits[0]
