"""Acquisition sensitivity tests for formal articles. Never infer organic growth."""

from decimal import Decimal as D
import re

MONEY = r"(?:\d{1,3}(?:,\d{3})+|\d+)\.\d{2}"
SCALES = {"元": 1, "千元": 1000, "万元": 10000, "百万元": 1000000}


def disclosed_rows(pages):
    """Require unambiguous labels and a currency unit in the same note."""
    records = {"sales": [], "inventory": []}
    for n, page in enumerate(pages, 1):
        text = " ".join(page.split())
        if re.search(
            "母公司财务报表|同一控制下企业合并(?!不)",
            text.replace("非同一控制下企业合并", ""),
        ):
            continue
        units = set(re.findall(r"单位[：:]\s*(?:人民币)?(百万元|万元|千元|元)", text))
        if len(units) != 1:
            continue
        scale = SCALES[units.pop()]
        if not re.search("非同一控制下.*企业合并|被购买方|购买日可辨认", text):
            continue
        patterns = {
            "sales": r"购买日(?:起)?至(?:报告|本)?期末(?:被购买方)?(?:的)?(?:营业)?收入[：: ]+",
            "inventory": r"存货(?:在)?购买日(?:的)?公允价值[：: ]+",
        }
        # A fair value column must precede book value in the same table.
        head = re.search(r"购买日(?:的)?公允价值\s*购买日(?:的)?账面价值", text)
        if head and not re.search("账面价值.*?公允价值", text[: head.start()]):
            pair = r"购买日(?:的)?公允价值\s*购买日(?:的)?账面价值"
            heads = re.match(r"(?:"+pair+r"\s*)+",text[head.start():])
            count = len(re.findall(pair,heads.group()))
            for m in re.finditer(r"存货(?:\s+"+MONEY+r")+(?![\d.,])",text[head.end():]):
                values = m.group().split()[1:]
                if len(values)!=2*count:
                    continue
                if re.search(
                    "合计|负债|单位[：:]", text[head.end() : head.end() + m.start()]
                ):
                    continue
                records["inventory"].append(
                    dict(
                        page=n,
                        text=m.group(),
                        yuan=str(sum(D(x.replace(",", "")) for x in values[::2])*scale),
                    )
                )
        for kind, pattern in patterns.items():
            for match in re.finditer(pattern + "(" + MONEY + r")(?![\d.,])", text):
                value = D(match[1].replace(",", "")) * scale
                records[kind].append(dict(page=n, text=match.group(), yuan=str(value)))
    return {
        k: v[0] for k, v in records.items() if len(v) == 1 and len(v[0]["text"]) >= 12
    }


def sensitivity(ledger, records):
    from comparison_basis import require_pair

    facts = ledger["facts"]
    key = "subsidiary_acquire_cash"
    cash = facts.get(key, {})
    if (
        cash.get("classification") != "DISCLOSED"
        or cash.get("scope") != "consolidated"
        or cash.get("period") != ledger["issuer"]["fiscal_period"]
        or cash.get("unit") != "元"
        or cash.get("source_sha256") != ledger["source"]["original_bytes_sha256"]
        or D(cash["yuan"]) <= 0
    ):
        return []
    lines = [
        f"第{cash['page']}页取得子公司及其他营业单位净付现{D(cash['yuan'])/10**8:.4f}亿元，属于投资现金流，不能当作经营占用。"
    ]
    for kind, base, caption, boundary in [
        (
            "sales",
            "rev",
            "合并收入同比变动",
            "购买日后收入和内部抵销的关系尚未核实，差额不能认定为内生增长。",
        ),
        (
            "inventory",
            "inventory",
            "存货较上年末变动",
            "购买日公允价值是时点数，后续销售与跌价会改变余额，差额不能认定为自主备货或现金占用。",
        ),
    ]:
        if kind not in records or base not in facts or base + "_prior" not in facts:
            continue
        if any(
            facts[base + suffix].get("scope") != "consolidated"
            or facts[base + suffix].get("unit") != "元"
            or facts[base + suffix].get("source_sha256") != cash["source_sha256"]
            for suffix in ("", "_prior")
        ):
            continue
        try:
            require_pair(ledger, base, base + "_prior")
        except ValueError:
            continue
        delta = D(facts[base]["yuan"]) - D(facts[base + "_prior"]["yuan"])
        value = D(records[kind]["yuan"])
        lines.append(
            f"[quote:acq_{kind}]。{caption}{delta/10**8:+.4f}亿元。仅作敏感性检验，若全额扣除该项{value/10**8:.4f}亿元，差额为{(delta-value)/10**8:+.4f}亿元。{boundary}"
        )
    if len(lines) < 3:
        lines.append(
            "购买日后收入或存货公允价值缺少可唯一核对的同口径数据，缺证部分不推算。"
        )
    return lines


def table_sales(page, number):
    """Use the actual post-acquisition revenue column, never an adjacent cost/profit."""
    text = " ".join(page.get_text().split())
    units = set(re.findall(r"单位[：:]\s*(?:人民币)?(百万元|万元|千元|元)", text))
    if len(units) != 1 or "被购买方" not in text or "母公司财务报表" in text:
        return []
    matches = []
    for table in page.find_tables().tables:
        rows = table.extract()
        for i, header in enumerate(rows):
            labels = [re.sub(r"\s+", "", x or "") for x in header]
            if "被购买方名称" not in labels:
                continue
            start = i+1
            while start<len(rows) and rows[start][0] is None:
                labels = [x+re.sub(r"\s+","",y or "") for x,y in zip(labels,rows[start])]
                start += 1
            cols = [
                j
                for j, x in enumerate(labels)
                if re.fullmatch(
                    "购买日(?:起)?至(?:报告|本)?期末被购买方(?:的)?(?:营业)?收入", x
                )
            ]
            if len(cols) != 1 or not any("被购买方名称" in x for x in labels):
                continue
            j = cols[0]
            split = start>i+1 or '' in labels
            if split:
                left,_,right,_ = table.rows[i].cells[j]
                center = (left+right)/2
            values = {}
            for idx in range(start,len(rows)):
                subject = re.sub(r"\s+","",rows[idx][0] or "")
                columns=[k for k,box in enumerate(table.rows[idx].cells) if box and box[0]<=center<box[2]] if split else [j]
                if len(columns)!=1 or columns[0]>=len(rows[idx]) or not subject or subject in values or subject in ('合计','小计'):
                    return []
                value = re.sub(r"\s+", "", rows[idx][columns[0]] or "")
                if not re.fullmatch(MONEY,value):
                    return []
                values[subject]=value
            if values:
                total = sum(D(v.replace(',','')) for v in values.values())
                matches.append(dict(page=number,text=labels[j]+' '+'、'.join(k+' '+v for k,v in values.items()),
                                    yuan=str(total*SCALES[next(iter(units))])))
    return matches


def calculate(ledger):
    """Reopen the pinned source at apply time. Never interpolate authored money."""
    import hashlib
    import fin_intake as fi

    path = fi.ROOT / ledger["source"]["source_path"]
    if (
        hashlib.sha256(path.read_bytes()).hexdigest()
        != ledger["source"]["original_bytes_sha256"]
    ):
        raise ValueError("ACQUISITION_SOURCE_DRIFT")
    with fi.pymupdf().open(path) as doc:
        pages = [p.get_text() for p in doc]
        records = disclosed_rows(pages)
        candidates = []
        for i, text in enumerate(pages):
            if re.search(
                "购买日(?:起)?至(?:报告|本)?期末被购买方", re.sub(r"\s+", "", text)
            ):
                candidates.extend(table_sales(doc[i], i + 1))
        if candidates:
            if len(candidates) == 1 and (
                "sales" not in records
                or (records["sales"]["page"], records["sales"]["yuan"])
                == (candidates[0]["page"], candidates[0]["yuan"])
            ):
                records["sales"] = candidates[0]
            else:
                records.pop("sales", None)
    lines = sensitivity(ledger, records)
    for kind, record in records.items():
        citation = f"「{record['text']}」（原件第{record['page']}页）"
        lines = [line.replace("[quote:acq_" + kind + "]", citation) for line in lines]
    return lines


def attach(ledger, draft):
    if "subsidiary_acquire_cash" not in ledger["facts"]:
        return
    lines = calculate(ledger)
    if not lines:
        return
    article = draft["article"]
    article.setdefault("calculations", []).append("acquisition")
    article["essays"].append(
        dict(
            id="acquisition",
            eyebrow="合并范围",
            title="收购如何改变增长和资金占用的判断？",
            paragraphs=[f"[quote:acq_line_{i}]" for i in range(len(lines))],
        )
    )
