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


# Ratios and balances have different reporting dates. Neither depends on
# availability of the two-period daily-balance decomposition.
FLOW_RATIOS = {'加权平均净资产收益率': 'roe', '总资产收益率': 'roa', '净利差': 'spread', '净息差': 'nim'}
END_RATIOS = {
    '资本充足率': 'capital',
    '核心一级资本充足率': 'core',
    '一级资本充足率': 'tier',
    '不良贷款率': 'npl',
    '拨备覆盖率': 'coverage',
}
PERCENT = r'-?\d+(?:\.\d+)?%?'


def ratio_rows(rows, flow, stock):
    header = None
    out = {}
    for row in rows:
        name, *cells = row['text']
        if re.search(r'指标[（(][%％][）)]', name):
            header = None
            for basis, dates in [('flow', flow), ('end', stock)]:
                if all(cells.count(d) == 1 for d in dates):
                    header = (basis, dates, [cells.index(d) for d in dates], row)
            continue
        if not header:
            continue
        basis, dates, cols, witness = header
        key = (FLOW_RATIOS if basis == 'flow' else END_RATIOS).get(name)
        if name == '成本收入比':
            key = 'efficiency'
        if not key or not all(re.fullmatch(PERCENT, cells[j]) for j in cols):
            continue
        amounts = [cells[j].rstrip('%') for j in cols]
        for cell in cells:
            move = re.fullmatch(r'(上升|下降)([\d.]+)个百分点', cell)
            if move and (D(amounts[0]) - D(amounts[1])) != D(move[2]) * (1 if move[1] == '上升' else -1):
                raise ValueError('RATIO_CHANGE_CONFLICT ' + key)
        if key in out:
            raise ValueError('DUPLICATE_RATIO ' + key)
        out[key] = dict(header=witness, row=row, dates=dates, unit='%', values=amounts)
    return out


def average_snapshot(rows, period, unit):
    if (
        len(rows) < 3
        or rows[0]['text'][1:] != [period, '']
        or rows[1]['text'][1:] not in (['平均余额', '平均利率（%）'], ['平均余额', '平均利率(%)'])
    ):
        return
    values = {}
    children = {}
    parent = None
    for r in rows[2:]:
        k, bal, rate = r['text']
        k = k.rstrip('：:')
        if not bal and not rate:
            if k == '其中' and values:
                parent = next(reversed(values))
                children[parent] = []
            elif not (parent and k.startswith('按')):
                return
            continue
        if not k or k in values or not AMOUNT.fullmatch(bal) or not re.fullmatch(PERCENT, rate):
            return
        values[k] = [str(value(bal) * D(unit['scale'])), rate.rstrip('%')]
        if parent:
            if not k.endswith(parent):
                parent = None
            else:
                children[parent].append(k)
    if not {'生息资产', '付息负债'} <= values.keys():
        return
    # Parents replace their children. A changed hierarchy cannot silently
    # turn a missing continuation into a complete structure.
    # Some grids omit 其中. Only an adjacent run of identically suffixed
    # children whose exact amounts exhaust the parent establishes nesting.
    for idx, k in enumerate(values):
        if k not in ('贷款', '存款') or k in children:
            continue
        group = []
        for child in list(values)[idx + 1 :]:
            if not child.endswith(k):
                break
            group.append(child)
        if group and sum(D(values[c][0]) for c in group) == D(values[k][0]):
            children[k] = group
    nested = {k for group in children.values() for k in group}
    labels = [k for k in values if k not in nested]
    if labels[0] != '生息资产' or '付息负债' not in labels:
        return
    split = labels.index('付息负债')
    children.update(生息资产=labels[1:split], 付息负债=labels[split + 1 :])
    for parent, group in children.items():
        if not group:
            return
        if sum(D(values[x][0]) for x in group) != D(values[parent][0]):
            raise ValueError('AVERAGE_COMPONENT_CONFLICT ' + parent)
    return dict(period=period, unit=unit, rate_unit='%', rows=rows, values=values)


def interest_columns(rows, periods, unit, expected):
    if len(rows) < 3 or rows[-1]['text'][0] not in ('合计', '总计'):
        return
    header = rows[0]['text']
    if any(header.count(d) != 1 for d in periods):
        return
    cols = [header.index(d) for d in periods]
    if any(rows[1]['text'][i] != '金额' for i in cols):
        return
    values = {}
    for row in rows[2:]:
        label = row['text'][0]
        if not label or label in values or not all(AMOUNT.fullmatch(row['text'][i]) for i in cols):
            return
        values[label] = [str(value(row['text'][i]) * D(unit['scale'])) for i in cols]
    total = values.pop(rows[-1]['text'][0])
    if list(map(D, total)) != expected:
        raise ValueError('INTEREST_CROSS_TABLE_CONFLICT')
    # '其中' is not a sibling. Only suppress children when their subtotal
    # agrees in both columns, and the residual siblings close independently.
    labels = list(values)
    for j, name in enumerate(labels):
        if not name.startswith(('其中：', '其中:')):
            continue
        if not j:
            return
        for end in range(j + 1, len(labels) + 1):
            if all(
                sum(D(values[k][i]) for k in labels[j:end]) == D(values[labels[j - 1]][i]) for i in (0, 1)
            ):
                for k in labels[j:end]:
                    del values[k]
                break
        else:
            return
    if not all(sum(D(v[i]) for v in values.values()) == expected[i] for i in (0, 1)):
        return
    return dict(rows=rows, unit=unit, dates=periods, values=values, total=total)


def bank_tables(doc, ledger):
    from table_evidence import ruled, money_header, continued
    from statement_extract import stock_dates

    issuer = ledger['issuer']
    period = issuer['fiscal_period']
    months = {'Q1': 3, '3M': 3, 'H1': 6, '9M': 9, 'Q3': 9, 'FY': 12, 'A': 12}.get(period[4:])
    if not months or issuer.get('restatement_review_required'):
        return {}
    dates = stock_dates(period)
    stocks = [
        re.sub(r'-(\d+)-(\d+)', lambda m: f'年{int(m[1])}月{int(m[2])}日', dates[k])
        for k in ('current', 'prior')
    ]
    flow = [issuer[k][:4] + f'年1-{months}月' for k in ('fiscal_period', 'comparative_period')]
    out = {}
    limit = ledger['facts']['nii']['page'] - 1
    for i in range(limit):
        page = doc[i]
        flat = squash(page.get_text())
        if '核心一级资本充足率' in flat and '截至报告期末' in flat:
            m = re.search(
                r'截至报告期末，(?:公司|本集团)核心一级资本充足率、一级资本充足率及资本充足率分别为([\d.]+)%、([\d.]+)%及([\d.]+)%',
                flat,
            )
            if m:
                out['capital_sentence'] = dict(
                    page=i + 1, period=stocks[0], raw=m[0], values=list(m.groups()), unit='%'
                )
        if not re.search(r'指标[（(]%|平均余额.*平均利率|利息(?:收入|支出).*占比', flat):
            continue
        for prefix, rows in ruled(page):
            if len(rows) < 2 or re.search('母公司|本行单体|本行口径', prefix[-90:]):
                continue
            ratios = ratio_rows(rows, flow, stocks)
            if ratios:
                existing = out.setdefault('ratios', {})
                if existing.keys() & ratios.keys():
                    raise ValueError('BANK_RATIO_AMBIGUOUS')
                existing.update(ratios)
            unit = money_header(prefix)
            if not unit or not rows[0]['text'][1:] or flow[0] not in rows[0]['text']:
                continue
            key = None
            if '平均余额' in ''.join(rows[1]['text']) and '生息资产' in prefix[-65:]:
                key = 'average'
            elif '占比' in ''.join(rows[1]['text']):
                title = re.findall(r'利息(收入|支出)', prefix[-90:])
                if title:
                    key = 'fin_interest_income' if title[-1] == '收入' else 'fin_interest_expense'
            if not key:
                continue
            if (
                i + 1 < limit
                and rows[-1]['text'][0] != '合计'
                and rows[-1]['boxes'][0]
                and rows[-1]['boxes'][0][3] > page.rect.height * 0.8
            ):
                rows = continued(rows, ruled(doc[i + 1]))
            if key == 'average':
                result = average_snapshot(rows, flow[0], unit)
            else:
                delta(ledger, key)
                result = interest_columns(
                    rows, flow, unit, [D(ledger['facts'][key + s]['yuan']) for s in ('', '_prior')]
                )
            if result:
                if key in out:
                    raise ValueError('BANK_TABLE_AMBIGUOUS ' + key)
                out[key] = result
    ratios = out.get('ratios', {})
    cap = out.get('capital_sentence')
    if cap:
        for k, v in zip(('core', 'tier', 'capital'), cap['values']):
            if k in ratios and D(v) != D(ratios[k]['values'][0]):
                raise ValueError('CAPITAL_CONFLICT')
    return out
