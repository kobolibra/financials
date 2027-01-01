"""Physical table continuity. Store the proof with the PDF, replay it before use."""

import re
from decimal import Decimal as D, ROUND_HALF_UP


def aligned(cells, boxes):
    # Same right-edge tolerance as check_component; never collapse an absent column.
    return (
        len(cells) == len(boxes)
        and all(abs(c["bbox"][2] - b[2]) <= 10 for c, b in zip(cells, boxes))
        and all(b[2] - a[2] > 20 for a, b in zip(boxes, boxes[1:]))
    )


def statement_source_unit(fact, *, require_explicit=False):
    """Resolve the printed unit from canonical source-cell scale, not yuan value.

    Historical replays predate fact_fields annotation.  For those only, the
    extractor's original conversion scale is admissible as a candidate unit;
    statement_link must still match it to the unique printed header on the
    previous physical page. Current eight-field ledgers require explicit unit.
    """
    cells = fact.get("source_cells", [])
    if len(cells) != 1:
        return None
    try:
        scale = D(str(cells[0].get("unit_scale", "1")))
    except (ValueError, ArithmeticError):
        return None
    derived = next((unit for unit, multiplier in SCALES.items() if scale == multiplier), None)
    declared = fact.get("source_unit")
    if declared is not None:
        return declared if declared == derived else None
    if require_explicit or fact.get("extraction") != "STATEMENT_EXTRACT_CANON_V1":
        return None
    return derived


def statement_link(doc, ledger, row, prefix):
    """A continued two-column statement must preserve both group columns and the preceding table."""
    from fin_intake import rows_on_page, squash
    from bank_candidate import paired_header
    from statement_pages import printed_page

    stock = row["table"] == "合并资产负债表"
    if row["table"] not in ("合并利润表","合并资产负债表") or row["page"] < 2:
        return None
    prev = printed_page(doc[row["page"] - 2])
    page = printed_page(doc[row["page"] - 1])
    facts = ledger["facts"]
    pair = [facts.get(("assets" if stock else "rev") + s, {}) for s in ("", "_prior")]
    from fact_fields import SCHEMA
    explicit = ledger.get("issuer", {}).get("fact_schema") == SCHEMA
    unit = statement_source_unit(row, require_explicit=explicit)
    if unit is None or any(
        f.get("page") != row["page"] - 1
        or f.get("table") != row["table"]
        or statement_source_unit(f, require_explicit=explicit) != unit
        for f in pair
    ):
        return None
    periods = [ledger["issuer"][k] for k in ("fiscal_period", "comparative_period")]
    if stock:
        from statement_extract import stock_dates
        periods = [stock_dates(periods[0])[side] for side in ("current","prior")]
    if any(
        f["period"] != period or f["scope"] != "consolidated"
        for f, period in zip(pair, periods)
    ):
        return None
    boxes = [a["source_cells"][0]["bbox"] for a in pair]
    heading = squash(prev.get_textbox((0, 0, prev.rect.width, boxes[0][1])))
    period = ledger["issuer"]["fiscal_period"]
    if stock:
        stamps = ["%d年%d月%d日" % tuple(map(int,p.split("-"))) for p in periods]
        if not re.search(".*?".join(stamps),heading.split(row["table"])[-1]):
            return None
    if (
        row["table"] not in heading
        or (not stock and not paired_header(heading, period, False))
        or abs(prev.rect.width - page.rect.width) > 2
    ):
        return None
    end = squash(prev.get_text()).split(row["table"])[-1]
    prefix = re.sub(r"归属于?母公司(?:股东|所有者)", "归属", prefix)
    if stock:
        prefix = prefix.replace("归属于母公司所有者权益", "归属权益")
    if re.search(
        "母公司|现金流量表|资产负债表|每股收益|综合收益总额|附注[:：]", end + prefix
    ):
        return None
    if re.search("单位|人民币|本期|上期|利润表|合并报表|20[0-9]{2}年", prefix):
        name = ledger["issuer"]["name"]
        masthead = (
            name
            + period[:4]
            + "年"
            + {"H1": "半年度", "FY": "年度"}.get(period[4:], "")
            + "报告"
        )
        prefix = prefix.removeprefix(masthead)
        if re.search("单位|人民币|本期|上期|利润表|合并报表|20[0-9]{2}年", prefix):
            return None
    if re.search("公司|集团|银行|项目|附注", prefix):
        return None
    old = [x for x in rows_on_page(prev) if len(x["numbers"]) >= 2]
    if (old and old[-1]["label"] == "/" and old[-1]["y"] > .9*prev.rect.height
            and [c["printed"] for c in old[-1]["numbers"]]==[str(row["page"]-1),str(len(doc))]):
        old.pop()
    new = [x for x in rows_on_page(page) if x["numbers"]]
    if (
        not old
        or not new
        or old[-1]["y"] < prev.rect.height * 0.60
        or new[0]["y"] > page.rect.height * 0.30
    ):
        return None
    target = row["source_cells"][0]["bbox"]
    for line in [old[-1]] + new:
        cells = line["numbers"]
        if not aligned(cells, boxes):
            return None
        if any(c["bbox"] == target for c in cells) and line is not old[-1]:
            side = next(i for i, c in enumerate(cells) if c["bbox"] == target)
            if row["period"] != periods[side] or row["scope"] != "consolidated":
                return None
            units = set(
                re.findall(
                    r"(?:单位[：:]?(?:人民币)?|人民币)(百万元|万元|千元|元)", heading
                )
            )
            if units != {unit}:
                return None
            return dict(
                header_page=row["page"] - 1,
                header=heading,
                anchor_boxes=boxes,
                period=periods[side],
                scope=row["scope"],
                unit=unit,
                column=side,
                page=row["page"],
                cell=target,
            )
    return None


def collect(doc, ledger):
    from fin_intake import squash
    from statement_pages import printed_page

    links = {}
    facts = ledger["facts"]
    if "rev" in facts and facts["rev"].get("page"):
        for key, row in facts.items():
            if (
                row.get("table") not in ("合并利润表","合并资产负债表")
                or row.get("page") != (facts.get("assets" if row["table"]=="合并资产负债表" else "rev",{}).get("page") or 0) + 1
                or row.get("extraction") != "STATEMENT_EXTRACT_CANON_V1"
            ):
                continue
            page = printed_page(doc[row["page"] - 1])
            top = row["source_cells"][0]["bbox"][1]
            prefix = squash(page.get_textbox((0, 0, page.rect.width, top)))
            if row["table"] not in prefix:
                link = statement_link(doc, ledger, row, prefix)
                if link:
                    links[key] = link
                elif row["table"]=="合并利润表" and ledger.get("financial_scope", {}).get("model") == "trust":
                    raise ValueError("BANK_TABLE_HEADER " + key)
    result = dict(
        version=1,
        source=ledger["source"]["original_bytes_sha256"],
        issuer=ledger["issuer"]["code"],
        links=links,
    )
    if "fin_interest_income" in facts and "fin_interest_expense" in facts:
        result["daily"] = daily_pairs(doc, facts, ledger["issuer"])
        if ledger["issuer"].get("statement_format") == "bank" and not ledger.get("financial_scope"):
            evidence = noninterest_total(doc, ledger)
            if evidence:
                result["income_partition"] = evidence
    return result


SCALES = {"元": 1, "千元": 1000, "万元": 10000, "百万元": 1000000}


def daily_pairs(doc, facts, issuer):
    """Match daily management balances to reported flows at printed precision only.
    Never label an issuer average as a consolidated balance or solve for a rounded rate.
    """
    from fin_intake import squash, rows_on_page
    from notes_extract import num

    fy, cp = issuer["fiscal_period"], issuer["comparative_period"]
    end = {"H1": 6, "Q1": 3, "9M": 9, "FY": 12}.get(fy[4:])
    if not end or cp != str(int(fy[:4]) - 1) + fy[4:]:
        return {}
    dates = "".join(x[:4] + f"年1-{end}月" for x in (fy, cp))
    pattern = r"单位[:：](?:人民币)?(百万元|千元|万元|元)(?:项目)?" + dates
    flows = {"利息收入": "fin_interest_income", "利息支出": "fin_interest_expense"}
    balances = {"生息资产合计": "assets", "付息负债合计": "funding"}
    found = {}
    for n, page in enumerate(doc, 1):
        text = squash(page.get_text())
        if dates not in text:
            continue
        for m in re.finditer(pattern, text):
            body = re.split(r"单位[:：]|母公司|本行口径", text[m.end() :])[0]
            daily = body.startswith("资产平均余额") and "日均余额" in body
            if "母公司" in text[max(0, m.start() - 12) : m.start()]:
                continue
            if daily:
                if (
                    not all(x in body for x in balances)
                    or len(re.findall(r"平均余额平均利率[（(]%[）)]", body)) != 4
                    or not re.search("本(?:公司|集团)的日均余额", body)
                ):
                    continue
                targets = balances
            elif re.match(r"同比变动[（(]%[）)](?:金额占比[（(]%[）)]){2}", body):
                if not all(name in body for name in flows):
                    continue
                targets = flows
            else:
                continue
            rows = rows_on_page(page)
            anchors = []
            for name, key in targets.items():
                hit = [row for row in rows if squash(row["label"]) == name]
                if len(hit) != 1:
                    return {}
                cells = hit[0]["numbers"]
                if (
                    len(cells) != (4 if daily else 5)
                    or name + "".join(c["printed"] for c in cells) not in body
                ):
                    return {}
                if anchors and not aligned(cells, anchors):
                    return {}
                anchors = [c["bbox"] for c in cells]
                for i, suffix in enumerate(("", "_prior")):
                    c = cells[2 * i]
                    unit = m[1]
                    if not re.fullmatch(r"\d[\d,]*", c["printed"]):
                        return {}
                    value = num(c["printed"])
                    if value <= 0 or key + suffix in found:
                        return {}
                    if not daily:
                        f = facts.get(key + suffix, {})
                        if (
                            f.get("scope") != "consolidated"
                            or f.get("period") != (fy, cp)[i]
                            or num(cells[2 * i + 1]["printed"]) != 100
                            or (D(f["yuan"]) / SCALES[unit]).quantize(
                                D(1), rounding=ROUND_HALF_UP
                            )
                            != value
                        ):
                            return {}
                    found[key + suffix] = dict(
                        page=n,
                        header=m[0],
                        row=name,
                        period=(fy, cp)[i],
                        scope=(
                            re.search("本(?:公司|集团)的日均余额", body)[0]
                            if daily
                            else "披露利息构成"
                        ),
                        unit=unit,
                        yuan=str(value * SCALES[unit]),
                        cell=c,
                        adjacent=cells[2 * i + 1],
                    )
    return found if len(found) == 8 else {}


def noninterest_total(doc, ledger):
    """Alternative *printed* partition. Do not derive any missing component."""
    from fin_intake import rows_on_page, squash
    from statement_extract import value, AMOUNT
    from sector_analysis import BANK_LINES

    facts, issuer = ledger["facts"], ledger["issuer"]
    periods = [issuer[k] for k in ("fiscal_period", "comparative_period")]
    suffixes = ("", "_prior")
    absent = [k+s for k,_ in BANK_LINES for s in suffixes
              if (k in facts or k+"_prior" in facts) and k+s not in facts]
    months = {"Q1":3, "H1":6, "9M":9, "FY":12}
    end = months.get(periods[0][4:])
    if (len(absent) != 1 or not end or periods[0][4:] != periods[1][4:]
            or not all(k+s in facts for k in ("rev","nii") for s in suffixes)):
        return None
    key = absent[0].removesuffix("_prior")
    if key in ("nii", "fee_net", "investment_income", "fair_value"):
        return None
    peer = facts[key if absent[0].endswith("_prior") else key+"_prior"]
    if peer.get("table") != "合并利润表":
        return None
    page = peer["page"]
    anchor = facts["rev" + ("_prior" if absent[0].endswith("_prior") else "")]
    if (page != anchor["page"] or anchor.get("table")!=peer["table"]
            or anchor.get("source_unit")!=peer.get("source_unit")):
        return None
    lines = [row for row in rows_on_page(doc[page-1])
             if any(c["bbox"] == peer["source_cells"][0]["bbox"] for c in row["numbers"])]
    if len(lines) != 1:
        return None
    dash = [c for c in lines[0]["numbers"] if c["printed"] in ("-","—","–")
            and abs(c["bbox"][2] - anchor["source_cells"][0]["bbox"][2]) <= 8]
    if len(dash) != 1:
        return None
    matches = []
    for n in range(page-1):
        pg = doc[n]
        text = squash(pg.get_text())
        if "非利息净收入" not in text or issuer["name"] not in text:
            continue
        rows = rows_on_page(pg)
        for i, row in enumerate(rows):
            if i < 3 or squash(row["label"]) != "非利息净收入":
                continue
            block = rows[i-2:i+1]
            if [squash(x["label"]) for x in block[:2]] not in (
                    ["营业收入","其中：利息净收入"],["营业收入","其中：净利息收入"]):
                continue
            prefix = squash(pg.get_textbox((0,0,pg.rect.width,block[0]["y"]-4)))
            header = prefix.rsplit("单位",1)[-1]
            unit = re.match(r"[:：](?:人民币)?(百万元|万元|千元|元)",header)
            if (not unit or "母公司" in header or "本行" in header or
                    re.findall(r"(20\d\d)年1[-—至](\d{1,2})月", header) != [(p[:4],str(end)) for p in periods]):
                continue
            cells = [x["numbers"][:2] for x in block]
            if not all(len(pair)==2 and all(AMOUNT.fullmatch(c["printed"]) for c in pair)
                       and aligned(pair,[a["bbox"] for a in cells[0]]) for pair in cells):
                continue
            for j,s in enumerate(suffixes):
                rev, nii, other = [value(pair[j]["printed"])*SCALES[unit[1]] for pair in cells]
                if (rev != nii+other or any(
                        facts[k+s]["scope"]!="consolidated" or facts[k+s]["period"]!=periods[j]
                        or D(facts[k+s]["yuan"])!=v for k,v in (("nii",nii),("rev",rev)))):
                    raise ValueError("BANK_PARTITION_CONFLICT")
            matches.append(dict(page=n+1, header=header, unit=unit[1], cells=cells,
                                periods=periods, unresolved=absent, dash=dash[0]))
    return matches[0] if len(matches)==1 else None


def ruled(page):
    """Materialise cells before changing pages. Never join across a vertical rule."""
    from fin_intake import squash

    if not hasattr(page, 'find_tables'):
        return []
    out = []
    for table in page.find_tables().tables:
        top = table.bbox[1]
        prefix = squash(page.get_text(clip=(0, 0, page.rect.width, top)))
        rows = [
            dict(
                page=page.number + 1,
                text=[squash(x or '') for x in cells],
                boxes=[[round(x, 2) for x in b] if b else None for b in row.cells],
            )
            for cells, row in zip(table.extract(), table.rows)
        ]
        if rows:
            out.append((prefix, rows))
    return out


def money_header(prefix):
    from statement_extract import header_unit

    match = re.search(r'(?:金额)?单位[：:](?:人民币)?(?:百万|千|万)?元$', prefix)
    if match and not re.search('母公司报表|母公司口径|本行单体|本行口径|外币', prefix[-90:]):
        return dict(printed=match[0], scale=str(header_unit(match[0])))


def continued(rows, following):
    """Only an adjacent, unheaded continuation with the same physical lanes."""
    if not following:
        return rows
    prefix, more = following[0]
    last, first = rows[-1], more[0]
    if (
        first['page'] != last['page'] + 1
        or not re.fullmatch(r'\d*', prefix)
        or len(first['boxes']) != len(last['boxes'])
        or any(not a or not b or abs(a[2] - b[2]) > 2 for a, b in zip(first['boxes'], last['boxes']))
    ):
        return rows
    return rows + more
