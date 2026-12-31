"""Counterfactuals use signed statement amounts, never rounded percentages."""

from decimal import Decimal as D
import re

from comparison_basis import require_pair


def delta(ledger, key):
    require_pair(ledger, key, key + "_prior")
    pair = [ledger["facts"][key + s] for s in ("", "_prior")]
    for f, k in zip(pair, ("fiscal_period", "comparative_period")):
        if (
            f.get("scope") != "consolidated"
            or f.get("unit") != "元"
            or f.get("period") != ledger["issuer"][k]
            or f.get("source_sha256") != ledger["source"]["original_bytes_sha256"]
        ):
            raise ValueError("SENSITIVITY_SCOPE " + key)
    return D(pair[0]["yuan"]) - D(pair[1]["yuan"])


def amount(v):
    if not v:
        return "持平"
    return f"{v/10000:+,.2f}万元" if abs(v) >= 100 else f"{v:+,.2f}元"


def fixed(change, effect):
    remaining = change - effect
    if not remaining:
        return "同比持平"
    reversal = "由增转降" if change > 0 else "由降转增"
    result = (
        reversal
        if change * remaining < 0
        else ("仍增长" if remaining > 0 else "仍下降") if change else "由持平转为变动"
    )
    return f"{result}（{amount(remaining)}）"


def credit_test(ledger, rows):
    change = delta(ledger, "operating_profit")
    effect = delta(ledger, "credit_impairment")
    for i, s in enumerate(("", "_prior"), 1):
        if sum(row[i] for row in rows) != D(
            ledger["facts"]["credit_impairment" + s]["yuan"]
        ):
            raise ValueError("CREDIT_SUBTOTAL_DRIFT")
    line = f"营业利润同比{amount(change)}。仅将全部信用减值损益固定在上期，营业利润{fixed(change,effect)}。"
    receivable = [
        a - b
        for name, a, b in rows
        if re.fullmatch(r"应收账款(?:坏账|减值|信用减值)?损失", name)
    ]
    if len(receivable) == 1:
        line += f"只固定应收账款一项（贡献{amount(receivable[0])}），营业利润{fixed(change,receivable[0])}。"
    return line + "下期对照账龄、核销和回款，减值少计或转回本身不代表收现。"


def daily_bridge(daily, flow, base):
    def pair(k):
        return [D(daily[k + s]["yuan"]) for s in ("", "_prior")]

    amount_now, old = pair(flow)
    balance, prior = pair(base)
    if min(balance, prior) <= 0:
        raise ValueError("DAILY_BALANCE_DENOMINATOR")
    scale = ((balance - prior) * old / prior).quantize(D("0.01"))
    return scale, amount_now - old - scale


def risk_lines(doc, fy, daily):
    from fin_intake import squash, rows_on_page as fi_rows
    from notes_extract import num
    from statement_extract import stock_dates

    dates = stock_dates(fy)
    day = lambda s: "年".join([s[:4], str(int(s[5:7])) + "月" + s[-2:] + "日"])
    header = "资产质量指标" + day(dates["current"]) + day(dates["prior"])
    risk = []
    for n, page in enumerate(doc, 1):
        text = squash(page.get_text())
        if header not in text:
            continue
        body = text.split(header, 1)[1].split("注：")[0]
        parts = []
        for name in ("不良贷款率", "拨备覆盖率"):
            match = re.findall(
                name + r"([\d.]+)%([\d.]+)%(上升|下降)([\d.]+)个百分点", body
            )
            if len(match) != 1:
                break
            now, old, direction, move = match[0]
            if D(now) - D(old) != D(move) * (1 if direction == "上升" else -1):
                raise ValueError("QUALITY_CHANGE_CONFLICT")
            parts.append(f"{name}从{old}%到{now}%")
        if len(parts) == 2:
            risk.append(
                f"第{n}页，与上年末相比，"
                + "，".join(parts)
                + "。期末指标不能单独解释整个期间的信用成本，下期还要对照不良生成和核销。"
            )
    p = daily["assets"]["page"]
    lines = []
    for row in fi_rows(doc[p - 1]):
        if squash(row["label"]) not in ("净息差（%）", "净息差(%)"):
            continue
        cells = row["numbers"]
        if len(cells) != 2 or any(
            abs(c["bbox"][2] - daily["assets" + s]["adjacent"]["bbox"][2]) > 10
            for c, s in zip(cells, ("", "_prior"))
        ):
            continue
        now, old = [num(c["printed"]) for c in cells]
        lines.append(
            f"第{p}页披露的净息差从{old}%变为{now}%，同比{(now-old)*100:+g}个基点。"
        )
    return (lines[0] if len(lines) == 1 else "") + (risk[0] if len(risk) == 1 else "")


def bank_copy(ledger, doc):
    from table_evidence import daily_pairs

    issuer = ledger["issuer"]
    daily = ledger["table_evidence"]["daily"]
    if not daily or daily != daily_pairs(doc, ledger["facts"], issuer):
        raise ValueError("DAILY_REPLAY_DRIFT")
    a, b = daily_bridge(daily, "fin_interest_income", "assets")
    c, d = daily_bridge(daily, "fin_interest_expense", "funding")
    residual = delta(ledger, "nii") - (a + b - c - d)
    if residual != delta(ledger, "fin_interest_income") - delta(
        ledger, "fin_interest_expense"
    ) - (a + b - c - d):
        raise ValueError("INTEREST_TOTAL_DRIFT")

    def balance(key):
        return "→".join(f"{D(daily[key+s]['yuan'])/10**8:,.2f}" for s in ("_prior", ""))

    return dict(
        daily_volume=f"第{daily['assets']['page']}页，{daily['assets']['scope']}（亿元），生息资产 {balance('assets')}，付息负债 {balance('funding')}。"
        f"按第{daily['fin_interest_income']['page']}页利息构成，以同期每元日均余额对应的上期收付息额不变估算，资产规模贡献{amount(a)}，负债规模贡献{amount(-c)}。",
        daily_rate=f"扣除规模后，收息端贡献{amount(b)}，付息端贡献{amount(-d)}。两端合计{amount(b-d)}，包含利率、结构与计息天数影响。"
        f"四项合计{amount(a+b-c-d)}，与合并净利息变动相差{abs(residual):,.2f}元。按附注列报精度对照，不把差额归因于定价，也不用舍入利率倒算。",
        daily_risk=risk_lines(doc, issuer["fiscal_period"], daily),
    )


def paired_note(doc, ledger, key, title, *, sparse=False):
    """Current/prior disclosure with a printed subtotal, possibly after a page break."""
    from fin_intake import rows_on_page, squash
    from notes_extract import num, AMT
    from table_evidence import aligned, SCALES

    issuer = ledger["issuer"]
    facts = ledger["facts"]
    if not all(
        k + s in facts
        for k in ("operating_profit", key)
        for s in ("", "_prior")
    ):
        return None
    expected = [D(facts[key + s]["yuan"]) for s in ("", "_prior")]
    found = []
    for p, page in enumerate(doc):
        text = squash(page.get_text())
        if re.search("母公司财务报表(?:主要项目|附注)|母公司报表项目",text):
            break
        if title not in text or "本期发生额" not in text:
            continue
        rows = rows_on_page(page)
        for i, row in enumerate(rows[:-2]):
            if not re.fullmatch(
                r"(?:[（(]?[一二三四五六七八九十\d]+[、.．）)])?" + re.escape(title),
                squash(row["label"]),
            ):
                continue
            j = i+1
            while j < len(rows)-1 and re.fullmatch(
                r"(?:[（(]\d+[)）][.．]?)?" + re.escape(title) + r"情况|√适用□不适用", squash(rows[j]["label"])
            ) and not rows[j]["numbers"]:
                j += 1
            if j>=len(rows)-1:
                continue
            unit = re.fullmatch(
                r"单位[：:](?:人民币)?(百万元|万元|千元|元)(?:币种[：:]人民币)?",
                squash(rows[j]["label"]),
            )
            heading = rows[j + 1]
            allowed = {"项目本期发生额上期发生额"}
            if key == "fair_value":
                allowed.add("产生公允价值变动收益的来源本期发生额上期发生额")
            if not unit or squash(heading["label"]) not in allowed:
                continue
            anchors = [
                w
                for w in page.get_text("words")
                if w[1] <= heading["y"] <= w[3] and w[4] in ("本期发生额", "上期发生额")
            ]
            if [w[4] for w in anchors] != ["本期发生额", "上期发生额"]:
                continue
            block = [
                (p + 1, r)
                for r in rows[j + 2 :]
                if not (
                    r["y"] > 0.90 * page.rect.height
                    and ((not r["label"] and len(r["numbers"]) == 1
                          and r["numbers"][0]["printed"].isdigit())
                         or (r["label"]=="/" and [c["printed"] for c in r["numbers"]]==[str(p+1),str(len(doc))]))
                )
            ]
            if (
                p + 1 < len(doc)
                and (block[-1][1] if block else heading)["y"] > 0.60 * page.rect.height
                and abs(doc[p + 1].rect.width - page.rect.width) <= 2
            ):
                nxt = rows_on_page(doc[p + 1])
                if (
                    nxt
                    and issuer["name"]
                    and squash(nxt[0]["label"]).startswith(issuer["name"])
                    and squash(nxt[0]["label"]) in text
                ):
                    nxt = nxt[1:]
                if nxt and nxt[0]["y"] < 0.30 * doc[p + 1].rect.height:
                    block.extend((p + 2, r) for r in nxt)
            # Bind one-sided disclosures to the right edges of the printed
            # subtotal, never to the first nonempty cell in a row.
            items = []
            boxes = None
            if sparse:
                total = next((r for _, r in block if squash(r["label"]) == "合计"), None)
                if not total or len(total["numbers"]) != 2:
                    continue
                boxes = [c["bbox"] for c in total["numbers"]]
                mid = (anchors[0][2] + anchors[1][0]) / 2
                if not (anchors[0][0] < boxes[0][2] < mid < boxes[1][0]
                        and anchors[1][0] < boxes[1][2]):
                    continue
            trace = []
            skip = 0
            for idx,(n, r) in enumerate(block):
                if skip:
                    skip -= 1
                    continue
                name = squash(r["label"])
                cells = r["numbers"]
                if not cells and idx+2<len(block):
                    pn, middle = block[idx+1]
                    qn, tail = block[idx+2]
                    if (n==pn==qn and not middle["label"] and not tail["numbers"]
                            and tail["y"]-r["y"]<=18 and not re.search("附注|单位|合计|母公司",name+tail["label"])):
                        name += squash(tail["label"])
                        cells = middle["numbers"]
                        skip = 2
                if sparse and len(cells) == 1 and name != "合计":
                    slots = [j for j, b in enumerate(boxes) if abs(b[2]-cells[0]["bbox"][2]) <= 10]
                    if len(slots) != 1 or not AMT.fullmatch(cells[0]["printed"]):
                        break
                    pair = [None, None]
                    pair[slots[0]] = num(cells[0]["printed"]) * SCALES[unit[1]]
                    if not re.fullmatch(r"[一-龥]+(?:损益|收益|费用|损失)", name):
                        break
                    items.append((name, *pair))
                    trace.append(dict(page=n, label=name, cells=cells, side=slots[0]))
                    continue
                if (
                    len(cells) != 2
                    or not all(AMT.fullmatch(c["printed"]) or re.fullmatch(r"-?\d{1,3}",c["printed"]) for c in cells)
                    or boxes
                    and not aligned(cells, boxes)
                ):
                    break
                if not boxes:
                    boxes = [c["bbox"] for c in cells]
                    mid = (anchors[0][2] + anchors[1][0]) / 2
                    if not (
                        anchors[0][0] < boxes[0][2] < mid
                        and boxes[1][0] > mid
                        and boxes[1][2] > anchors[1][0]
                    ):
                        break
                values = [num(c["printed"]) * SCALES[unit[1]] for c in cells]
                trace.append(dict(page=n,label=name,cells=cells))
                if name == "合计":
                    if (
                        items
                        and len(set(x[0] for x in items)) == len(items)
                        and values == expected
                        and all(any(x[j] is not None for x in items) for j in (1,2))
                        and [sum(x[j] for x in items if x[j] is not None) for j in (1, 2)] == expected
                    ):
                        found.append((p + 1, n, items, trace, unit[1]))
                    break
                name = re.sub(r"^[一二三四五六七八九十]+、", "", name)
                pattern = (r"[\u4e00-\u9fff，、]+(?:收益|利得|收入)|其他" if key=="investment_income"
                           else r"[\u4e00-\u9fff]+(?:损失|准备)")
                if key == "finance":
                    pattern = r"利息支出|利息收入|汇兑(?:损益|损失|收益|净损失)|手续费|其他"
                elif key == "fair_value":
                    pattern = r"[一-龥]+(?:损益|收益|损失)"
                elif key == "income_tax":
                    pattern = r"(?:当期|递延)所得税费用"
                elif sparse and key == "investment_income":
                    pattern = r"[一-龥，、]+(?:收益|利得|收入|损益)|其他"
                if not re.fullmatch(pattern, name):
                    break
                items.append((name, *values))
    if len(found) != 1:
        return None
    return found[0]


def loss_table(doc, ledger):
    result = paired_note(doc,ledger,"credit_impairment","信用减值损失")
    if not result:
        return None
    expected = [D(ledger["facts"]["credit_impairment"+s]["yuan"]) for s in ("","_prior")]
    start, end, items, _, _ = result
    pages = str(start) if start == end else f"{start}–{end}"
    changes = "，".join(
        k + amount(a - b) for k, a, b in sorted(items, key=lambda x: -abs(x[1] - x[2]))
    )
    return (
        f"第{pages}页信用减值损益由{amount(expected[1])}变为{amount(expected[0])}。同比贡献为{changes}。"
        + credit_test(ledger, items)
    )
