"""A PDF-first reading room. The automatic adapter is an optional second opinion."""

import hashlib
import json
from pathlib import Path
import re
from decimal import Decimal as D

import fin_intake as fi
from statement_extract import value, header_unit, norm
from research_capabilities import periods
from table_evidence import aligned


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")


def discover(path, root, automatic=None):
    root = Path(root)
    room = root / "source-review"
    room.mkdir(parents=True, exist_ok=False)
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    result = dict(pdf=sha, pages=[], publication_authorized=False, automatic="NOT_RUN", issues=[])
    with fi.pymupdf().open(path) as doc:
        for i, pg in enumerate(doc, 1):
            text = pg.get_text()
            rows = fi.rows_on_page(pg)
            words = [list(w[:5]) for w in pg.get_text("words")]
            hints = [
                j
                for j, r in enumerate(rows)
                if re.search(
                    r"单位|人民币|本期|上期|年度|报告期|合并|集团|母公司|同期|毛利率|本行|[年月日]",
                    r["label"],
                )
            ]
            item = dict(page=i, path=f"p{i}.json", header_candidates=hints, text_available=bool(text.strip()))
            write(
                room / item["path"],
                dict(pdf=sha, page=i, size=list(pg.rect), text=text, rows=rows, words=words),
            )
            result["pages"].append(item)
            if not text.strip():
                result["issues"].append(dict(page=i, code="NO_TEXT_LAYER"))
    write(room / "mapping.draft.json", dict(schema="source-map.v1", pdf=sha, tables=[]))
    write(room / "index.json", result)
    print("SOURCE_REVIEW_READY", room, sha, flush=True)
    if automatic:
        try:
            base = automatic()
            result["automatic"] = "BASELINE"
        except (Exception, SystemExit) as exc:
            result["automatic"] = "BLOCKED" if isinstance(exc, (SystemExit, ValueError)) else "ERROR"
            result["issues"].append(dict(code=type(exc).__name__, message=str(exc)[:1000]))
            print("AUTOMATIC_BASELINE_BLOCKED", str(exc)[:240])
        for p in root.glob("*/*/source-ledger.json"):
            l = json.loads(p.read_text())
            result["ledger"] = str(p.relative_to(root))
            result["unmapped"] = len(l.get("unmapped_review", {}).get("items", []))
            result["missing_pairs"] = [
                k
                for k in ("rev", "operating_profit", "parent_net", "net_profit", "cfo")
                if not all(k + s in l["facts"] for s in ("", "_prior"))
            ]
            result["issues"].extend(l.get("optional_issues", []))
        write(room / "index.json", result)
    return result


# Row references are zero-based within one physical page. Amounts are never
# supplied by the author, including when the automatic parser misses a row.


def require(condition, code="MAP_CONTRACT"):
    if not condition:
        raise ValueError(code)


def validate_lanes(kind, labels, columns, dates):
    """Date-major vs scope-major must be established anew for each table."""
    text = "".join(labels)
    if kind == "income":
        require("合并" in text and "利润表" in text and re.search(r"本?集团本(?:银行|行)", text), "MAP_GROUP")
        year = dates["flow_current"][:4]
        months = {"Q1": 3, "H1": 6, "9M": 9, "FY": 12}[dates["flow_current"][4:]]
        spans = re.findall(r"(\d+)个月", text)
        require(year + "年" in text and spans and set(map(int,spans)) == {months}, "MAP_CUMULATIVE")
        years = re.findall(r"(20\d\d)年", text)
        require(years[-4:] == [year, dates["flow_prior"][:4]] * 2, "MAP_FLOW_PERIOD")
        expected = ["group.current", "group.prior", "parent.current", "parent.prior"]
    elif kind in ("stock", "risk"):
        for date in (dates["stock_current"], dates["stock_prior"]):
            y, m, d = map(int, date.split("-"))
            require(f"{y}年{m}月{d}日" in text, "MAP_REPORT_DATE")
        require(
            text.index(dates["stock_current"][:4] + "年") < text.index(dates["stock_prior"][:4] + "年"),
            "MAP_STOCK_ORDER",
        )
        if kind == "stock":
            require(re.search(r"(?:集团(?:银行|本行)){2}", text), "MAP_STOCK_GROUP")
            expected = ["group.current", "parent.current", "group.prior", "parent.prior"]
        else:
            require("母公司" not in text and "本行口径" not in text and "单位：%" in text, "MAP_RISK_SCOPE")
            expected = ["reported.current", "reported.prior"]
    elif kind == "sales":
        require(
            "营业收入" in text
            and "本报告期上年同期" in text
            and "金额占营业收入比重金额占营业收入比重" in text
            and "母公司" not in text,
            "MAP_SALES_HEADER",
        )
        expected = ["reported.current", "weight.current", "reported.prior", "weight.prior", "growth"]
    else:
        raise ValueError("MAP_UNKNOWN_BASIS")
    require(columns == expected, "MAP_COLUMN_ORDER")


def parse_table(doc, spec, issuer):
    from fin_intake import squash

    require(set(spec) == {"basis", "page", "header", "unit", "columns", "rows"})
    kind = spec["basis"]
    pg = spec["page"]
    first, last = spec["header"]
    require(type(first) is int and type(last) is int and 0 <= first <= last and spec["rows"])
    lines = fi.rows_on_page(doc[pg - 1])
    require(last < len(lines), "MAP_HEADER_RANGE")
    # A year/date often has its digits in separate word boxes. Retain the
    # complete physical header rows as well as their original word boxes.
    words = doc[pg - 1].get_text("words")
    hw = [[list(w[:5]) for w in words if w[1] <= r["y"] <= w[3]] for r in lines[first : last + 1]]
    texts = ["".join(squash(w[4]) for w in sorted(ws)) for ws in hw]
    if kind == "risk":
        # Interleaved year and month/day lines: bind fragments by x, never by page order.
        years = [ws for ws in hw if sum(bool(re.fullmatch("20[0-9]{2}", w[4])) for w in ws) == 2]
        require(len(years) == 1, "MAP_RISK_PERIOD")
        centers = sorted(w[0] for w in years[0] if re.fullmatch("20[0-9]{2}", w[4]))
        for x in centers:
            text = "".join(
                w[4]
                for ws in hw
                for w in sorted(ws)
                if abs(w[0] - x) < (centers[1] - centers[0]) / 2 and re.fullmatch("[0-9年月日]+", w[4])
            )
            texts.append(text)
    dates = periods(issuer)
    require(dates, "MAP_PERIOD")
    units = {header_unit(x) for x in texts if header_unit(x)}
    require(len(units) <= 1, "MAP_AMBIGUOUS_UNIT")
    validate_lanes(kind, texts, spec["columns"], dates)
    scale = header_unit("".join(texts)) if kind != "risk" else D(1)
    require((kind == "risk") == (spec["unit"] == "%"), "MAP_UNIT_KIND")
    require(
        scale
        and {"元": 1, "万元": 10000, "千元": 1000, "百万元": 1000000, "%": 1}.get(spec["unit"]) == scale,
        "MAP_UNIT",
    )
    running = squash(lines[0]["label"])
    year = issuer["fiscal_period"][:4]
    report = {"H1": "半年度", "9M": "第三季度", "Q1": "第一季度", "FY": "年度"}[issuer["fiscal_period"][4:]]
    entity = issuer["name"].removesuffix("股份有限公司")
    require(
        (
            entity + year + "年" + report in running
            or issuer["name"] + year + "年" + report in running
            or issuer["name"] in "".join(texts)
        ),
        "MAP_ENTITY_PERIOD",
    )
    if kind == "income":
        require(issuer["name"] in "".join(texts), "MAP_GROUP_NAME")
    raw = []
    positions = None
    prev = (pg, last)
    for p, i, label in spec["rows"]:
        require(
            type(p) is int
            and type(i) is int
            and pg <= p <= min(pg + 1, len(doc))
            and (p, i) > prev
            and i >= 0,
            "MAP_PAGE_ORDER",
        )
        block = lines if p == pg else fi.rows_on_page(doc[p - 1])
        require(i < len(block), "MAP_ROW_RANGE")
        if p != prev[0]:
            tail = lines[prev[1] + 1 :]
            require(
                not tail
                or (
                    len(tail) == 1
                    and not tail[0]["label"]
                    and [c["printed"] for c in tail[0]["numbers"]] == [str(pg)]
                ),
                "MAP_CONTINUITY",
            )
            running = squash(block[0]["label"])
            require(issuer["name"] in running and year + "年" + report in running, "MAP_CONTINUATION")
        for extra in block[prev[1] + 1 if p == prev[0] else 1 : i]:
            require(
                not re.search("单位|母公司|本期|上期|合并|利润表|资产负债表", extra["label"]),
                "MAP_SEGMENT_BREAK",
            )
            if kind == "sales" and raw:
                require(not extra["label"].startswith(("按", "分")) or extra["numbers"], "MAP_AXIS_CHANGE")
        prev = p, i
        row = block[i]
        require(row["label"] == label and label, "MAP_ROW_DRIFT")
        cells = row["numbers"]
        require(len(cells) == len(spec["columns"]), "MAP_COLUMN_COUNT")
        if positions is None:
            positions = [c["bbox"] for c in cells]
        require(aligned(cells, positions), "MAP_COLUMN_DRIFT")
        units = "%" if kind == "risk" or "%" in label else spec["unit"]
        vals = {}
        for role, c in zip(spec["columns"], cells):
            token = c["printed"]
            if token in ("-", "—", "－"):
                require(role.startswith("parent.") and kind == "income", "MAP_MISSING")
                continue
            require(bool(re.fullmatch(r"[（(]?[+-]?\d+(?:,\d{3})*(?:\.\d+)?[）)]?%?", token)), "MAP_NUMBER")
            require(token.startswith(("(", "（")) == token.endswith((")", "）")), "MAP_SIGN")
            percent = role.startswith("weight") or role == "growth"
            require(token.endswith("%") == percent, "MAP_SCALE")
            vals[role] = str(value(token.rstrip("%")) * (1 if percent or units == "%" else scale))
        raw.append(dict(page=p, index=i, label=label, cells=cells, values=vals, unit=units))
    return dict(basis=kind, header=hw, dates=dates, rows=raw, columns=spec["columns"])


def read_map(doc, spec, issuer):
    """An invalid coordinate or unsupported layout is a controlled refusal."""
    try:
        return _read_map(doc, spec, issuer)
    except (IndexError, KeyError, TypeError, AttributeError, ArithmeticError) as exc:
        raise ValueError("MAP_INVALID_REFERENCE") from exc


def _read_map(doc, spec, issuer):
    require(
        isinstance(spec, dict)
        and set(spec) == {"schema", "pdf", "tables"}
        and spec["schema"] == "source-map.v1"
        and spec["pdf"] == issuer["filing_sha256"]
        and isinstance(spec["tables"], list)
        and spec["tables"],
        "MAP_SOURCE",
    )
    tables = []
    for table in spec["tables"]:
        if table["basis"] == "disclosure":
            from selected_disclosures import read
            tables.append(read(doc, table, issuer))
            continue
        require(type(table["page"]) is int and 1 <= table["page"] <= len(doc), "MAP_PAGE")
        if table["basis"] == "margin":
            from table_evidence import ruled, money_header

            require(set(table) == {"basis", "page", "grid", "axis", "columns", "labels", "unit"})
            pg = table["page"]
            require(
                type(table["grid"]) is int
                and table["grid"] >= 0
                and all(type(i) is int and i >= 0 for i in table["columns"].values()),
                "MAP_GRID",
            )
            pre, rows = ruled(doc[pg - 1])[table["grid"]]
            unit = money_header(pre)
            require(
                unit
                and {"元": 1, "万元": 10000, "千元": 1000, "百万元": 1000000}.get(table["unit"])
                == D(unit["scale"])
                and "母公司" not in pre[-80:],
                "MAP_UNIT",
            )
            require(issuer["name"] in pre and issuer["fiscal_period"][:4] + "年" in pre, "MAP_PAGE_SCOPE")
            # Confirm geometry and header semantics independently of an
            # automatic search for pages or table titles.
            from economic_tables import mix_header

            header, body, columns = mix_header(rows)
            require(
                columns == table["columns"] and {"rev", "cost", "rate", "points"} <= columns.keys(),
                "MAP_MARGIN_COLUMNS",
            )
            captured = []
            axis = None
            for row in body:
                label = "".join(row["text"][: min(columns.values())])
                if label.startswith(("分", "按")) and not any(row["text"][min(columns.values()) :]):
                    axis = label[1:]
                if axis != table["axis"] or label not in table["labels"]:
                    continue
                fields = {}
                for key, col in columns.items():
                    box = header["boxes"][col]
                    x = (box[0] + box[2]) / 2
                    hits = [j for j, b in enumerate(row["boxes"]) if b and b[0] < x < b[2]]
                    require(len(hits) == 1, "MAP_MARGIN_LANE")
                    (j,) = hits
                    fields[key] = dict(box=row["boxes"][j], printed=row["text"][j])
                require(len({tuple(z["box"]) for z in fields.values()}) == len(fields), "MAP_MERGED")
                captured.append(dict(label=label, page=pg, fields=fields))
            require([x["label"] for x in captured] == table["labels"] and captured, "MAP_MARGIN_MEMBERS")
            tables.append(dict(basis="margin", header=header, rows=captured, unit=unit, columns=columns))
        else:
            tables.append(parse_table(doc, table, issuer))
    return dict(mapping=spec, tables=tables)


def check_map(mapped, ledger):
    """Check the selected physical rows against each other and the statement anchors."""
    tables = mapped["tables"]
    facts = ledger["facts"]

    def pair(key):
        from research_capabilities import pair_ok

        require(pair_ok(ledger, key), "MAP_PAIR " + key)
        return tuple(D(facts[key + s]["yuan"]) for s in ("", "_prior"))

    def records(kind):
        return [r for t in tables if t["basis"] == kind for r in t["rows"]]

    def unique(rows):
        result = {r["label"]: r for r in rows}
        require(len(result) == len(rows), "MAP_DUPLICATE")
        return result

    sales = unique(records("sales"))
    mix = unique(records("margin"))
    require(len([t for t in tables if t["basis"] == "margin"]) <= 1, "MAP_MIX_AXIS")
    unique(records("risk"))
    if sales:
        for j, side in enumerate(("current", "prior")):
            total = pair("rev")[j]
            require(total > 0, "MAP_SALES_DENOMINATOR")
            require(
                sum(D(x["values"]["reported." + side]) for x in sales.values()) == total, "MAP_SALES_TOTAL"
            )
            for x in sales.values():
                weight = D(x["values"]["weight." + side])
                actual = D(x["values"]["reported." + side]) * 100 / total
                if abs(actual - weight) > D(5).scaleb(weight.as_tuple().exponent - 1):
                    # Displayed percentages are not inputs. Keep both representations
                    # and require a visible qualification when the amounts reconcile.
                    x.setdefault("weight_conflicts", {})[side] = str(actual)
    for table in tables:
        if table["basis"] != "margin":
            continue
        scale = D(table["unit"]["scale"])
        total = D(0)
        for row in table["rows"]:
            fields = row["fields"]
            rev, cost = [value(fields[x]["printed"]) * scale for x in ("rev", "cost")]
            require(
                row["label"] in sales and rev == D(sales[row["label"]]["values"]["reported.current"]),
                "MAP_MIX_REVENUE",
            )
            margin = fields["rate"]["printed"]
            require(margin.endswith("%") and rev > 0, "MAP_RATE")
            rate = D(margin[:-1])
            require(
                abs((rev - cost) * 100 / rev - rate) <= D(5).scaleb(rate.as_tuple().exponent - 1),
                "MAP_MARGIN_DRIFT",
            )
            total += cost
        require(
            total <= pair("cogs")[0] and (mix.keys() != sales.keys() or total == pair("cogs")[0]),
            "MAP_COST_TOTAL",
        )
    cap = unique(records("stock"))
    if cap:
        for col in ("group.current", "group.prior", "parent.current", "parent.prior"):
            require(all(k in cap for k in ("资本总额", "资本扣除项", "资本净额")), "MAP_CAPITAL_MISSING")
            gross, minus, net = [D(cap[k]["values"][col]) for k in ("资本总额", "资本扣除项", "资本净额")]
            require(gross - minus == net, "MAP_CAPITAL_TOTAL")
    income = records("income")
    if income:
        seen = {}
        primary = []
        for row in income:
            name = norm(row["label"])
            if name in seen:
                old = seen[name]
                require(
                    row["label"].endswith(("(续)", "（续）"))
                    and row["page"] == old["page"] + 1
                    and row["values"] == old["values"],
                    "MAP_INCOME_CARRY",
                )
                continue
            require(not row["label"].endswith(("(续)", "（续）")), "MAP_INCOME_CARRY")
            seen[name] = row
            primary.append(row)
        for row in primary:
            name = norm(row["label"])
            amounts = tuple(D(row["values"]["group." + s]) for s in ("current", "prior"))
            for j, suffix in enumerate(("", "_prior")):
                matches = [
                    f
                    for key, f in facts.items()
                    if key.endswith("_prior") == bool(suffix)
                    and f["page"] == row["page"]
                    and f.get("scope") == "consolidated"
                    and f.get("source_cells")
                    and f["source_cells"][0].get("bbox") == row["cells"][j]["bbox"]
                ]
                require(
                    matches
                    and all(
                        D(f["yuan"]) == amounts[j] * (-1 if f["source_cells"][0].get("sign_flipped") else 1)
                        and f["period"] == periods(ledger["issuer"])["flow_" + ("prior" if j else "current")]
                        for f in matches
                    ),
                    "MAP_LEDGER_CELL " + name,
                )
        for net, parent, minor in zip(pair("net_profit"), pair("parent_net"), pair("nci")):
            require(net == parent + minor, "MAP_ATTRIBUTION")
    return mapped


def replay(doc, ledger):
    observed = ledger.get("source_review")
    if observed is not None:
        data = read_map(doc, observed["mapping"], ledger["issuer"])
        require(check_map(data, ledger) == observed, "MAP_REPLAY_DRIFT")


def mapped_grid(mapped, page, grid):
    """Only supersede a vertically merged label spanning these exact source rows."""
    for table in mapped["tables"]:
        if table["basis"] != "stock" or table["rows"][0]["page"] != page:
            continue
        for row in grid:
            box = row["boxes"][0]
            if box and all(
                x["label"] in row["text"][0]
                and x["page"] == page
                and box[1] <= x["cells"][0]["bbox"][1] < box[3]
                for x in table["rows"]
            ):
                return True
    return False


def same_margin(mapped, mixes):
    """Do not print a second, shorter table when the main exhibit contains every cell."""
    for t in mapped["tables"]:
        if t["basis"] != "margin":
            continue
        spec = next(x for x in mapped["mapping"]["tables"] if x["basis"] == "margin")
        scale = D(t["unit"]["scale"])
        for mix in mixes:
            if mix["axis"] != spec["axis"] or mix["header"] != spec["page"]:
                continue
            rows = {x["label"]: x for x in mix["rows"]}
            for x in t["rows"]:
                if x["label"] not in rows:
                    return False
                row = rows[x["label"]]
                cells = x["fields"]
                require(
                    [value(cells[k]["printed"]) * scale for k in ("rev", "cost")]
                    == list(map(D, row["amounts"]))
                    and all(cells[k]["printed"] == row["cells"].get(k) for k in ("rate", "points")),
                    "MAP_MIX_CONFLICT",
                )
            return len(rows) > 1
    return False


def render(mapped, ledger, panels, quotes):
    from author_evidence import grid, pair, E

    def entries(kind):
        return [x for t in mapped["tables"] if t["basis"] == kind for x in t["rows"]]

    def amounts(row, scope):
        return [D(row["values"][scope + "." + s]) for s in ("current", "prior")]

    for table in mapped["tables"]:
        if table["basis"] == "disclosure":
            from selected_disclosures import render as render_disclosure
            render_disclosure(table, panels, quotes)

    sales = {x["label"]: x for x in entries("sales")}
    if sales:
        now, prior = pair(ledger, "rev")
        change = now - prior
        rows = []
        mix = {x["label"]: x["fields"] for x in entries("margin")}
        scale = next((D(t["unit"]["scale"]) for t in mapped["tables"] if t["basis"] == "margin"), None)
        for name, x in sales.items():
            a, b = amounts(x, "reported")
            rows.append((name, a, b, a - b))
        rows.sort(key=lambda row: -abs(row[-1]))
        for x in sales.values():
            for side, actual in x.get("weight_conflicts", {}).items():
                when = "上期" if side == "prior" else "本期"
                quotes["weight_boundary"] = (
                    quotes.get("weight_boundary", "")
                    + f"{x['label']}{when}收入占比表列{x['values']['weight.'+side]}%，按原元复算{D(actual):.4f}%，下文按金额计算增量。"
                )
        pages = sorted({x["page"] for x in entries("sales") + entries("margin")})
        panels["增收来源"] = grid(
            "各业务收入 · 亿元",
            ["业务", "上期", "本期", "增减"],
            [[n, f"{b/E:.2f}", f"{a/E:.2f}", f"{d/E:+.2f}"] for n, a, b, d in rows],
            pages,
            [3],
        )
        detail = []
        for i, (n, a, b, d) in enumerate(rows):
            share = f"，占净增量的{d/change:.2%}" if change and 0 < d / change <= 1 else ""
            name = n if n.endswith("收入") else n + "收入"
            quotes[f"business_{i}"] = f"{name}同比变动{d/E:+.2f}亿元{share}。"
            if n in mix:
                fields = mix[n]
                profit = a - value(fields["cost"]["printed"]) * scale
                pts = fields.get("points", {}).get("printed", "")
                require(pts.endswith("%"), "MAP_POINTS")
                quotes[
                    f"business_{i}"
                ] += f"毛利{profit/E:.2f}亿元，毛利率{fields['rate']['printed']}，同比变动{D(pts[:-1]):+.2f}个百分点。"
                detail.append([n, f"{profit/E:.2f}", fields["rate"]["printed"], f"{D(pts[:-1]):+.2f}"])
        if detail:
            panels["利润结构"] = grid(
                "披露成本的业务 · 毛利亿元，变动为百分点",
                ["业务", "毛利", "毛利率", "同比变化"],
                detail,
                pages,
                [3],
            )
    if entries("income"):
        keys = ["investment_income", "fair_value", "fx_gain"]
        if all(k in ledger["facts"] for k in keys):
            data = [pair(ledger, k) for k in keys]
            a, b = map(sum, zip(*data))
            labels = [ledger["facts"][k]["label"] for k in keys]
            panels["关联损益"] = grid(
                "合并损益 · 亿元，合计不另计入收入",
                ["项目", "上期", "本期", "同比"],
                [
                    [n, f"{y/E:.2f}", f"{x/E:.2f}", f"{(x-y)/E:+.2f}"]
                    for n, (x, y) in zip(labels + ["合计"], data + [(a, b)])
                ],
                [ledger["facts"][k]["page"] for k in keys],
                [3],
            )
            quotes["linked"] = (
                f"投资、估值和汇兑合计由{b/E:.2f}亿元变为{a/E:.2f}亿元，同比变动{(a-b)/E:+.2f}亿元。"
            )
    for kind, scopes in (("stock", ["group", "parent"]), ("risk", ["reported"])):
        for scope in scopes:
            rows = []
            title = dict(group="集团资本", parent="母行资本", reported="资产质量")[scope]
            for x in entries(kind):
                if x["unit"] != "%":
                    continue
                label = re.split("（%）|持平|下降|上升", x["label"])[0]
                a, b = amounts(x, scope)
                rows.append([label, f"{b}%", f"{a}%", f"{a-b:+.2f}"])
            if rows:
                panels[title] = grid(
                    title + " · 较上年末变动（百分点）",
                    ["项目", "上年末", "期末", "变化"],
                    rows,
                    [x["page"] for x in entries(kind)],
                    [3],
                )
                prefix = title + "中，"
                if kind == "stock":
                    net = next(x for x in entries(kind) if x["label"] == "资本净额")
                    a, b = amounts(net, scope)
                    prefix = (
                        "集团" if scope == "group" else "母行"
                    ) + f"资本净额较上年末变动{(a-b)/E:+,.2f}亿元。"
                quotes[scope + "_rates"] = (
                    prefix + "，".join(f"{n}从{old}到{new}" for n, old, new, _ in rows) + "。"
                )
