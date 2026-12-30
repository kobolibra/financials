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


def statement_link(doc, ledger, row, prefix):
    """A continued two-column P&L must preserve both group columns and the preceding table."""
    from fin_intake import rows_on_page, squash
    from bank_candidate import paired_header
    from statement_pages import printed_page

    if row["table"] != "合并利润表" or row["page"] < 2:
        return None
    prev = printed_page(doc[row["page"] - 2])
    page = printed_page(doc[row["page"] - 1])
    facts = ledger["facts"]
    pair = [facts.get("rev" + s, {}) for s in ("", "_prior")]
    if any(
        f.get("page") != row["page"] - 1
        or f.get("table") != row["table"]
        or f.get("source_unit") != row["source_unit"]
        for f in pair
    ):
        return None
    periods = [ledger["issuer"][k] for k in ("fiscal_period", "comparative_period")]
    if any(
        f["period"] != period or f["scope"] != "consolidated"
        for f, period in zip(pair, periods)
    ):
        return None
    boxes = [a["source_cells"][0]["bbox"] for a in pair]
    heading = squash(prev.get_textbox((0, 0, prev.rect.width, boxes[0][1])))
    period = ledger["issuer"]["fiscal_period"]
    if (
        row["table"] not in heading
        or not paired_header(heading, period, False)
        or abs(prev.rect.width - page.rect.width) > 2
    ):
        return None
    end = squash(prev.get_text()).split(row["table"])[-1]
    prefix = re.sub(r"归属于母公司(?:股东|所有者)", "归属", prefix)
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
            if units != {row["source_unit"]}:
                return None
            return dict(
                header_page=row["page"] - 1,
                header=heading,
                anchor_boxes=boxes,
                period=periods[side],
                scope=row["scope"],
                unit=row["source_unit"],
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
                row.get("table") != "合并利润表"
                or row.get("page") != facts["rev"]["page"] + 1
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
                elif ledger.get("financial_scope", {}).get("model") == "trust":
                    raise ValueError("BANK_TABLE_HEADER " + key)
    result = dict(
        version=1,
        source=ledger["source"]["original_bytes_sha256"],
        issuer=ledger["issuer"]["code"],
        links=links,
    )
    if "fin_interest_income" in facts and "fin_interest_expense" in facts:
        result["daily"] = daily_pairs(doc, facts, ledger["issuer"])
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
