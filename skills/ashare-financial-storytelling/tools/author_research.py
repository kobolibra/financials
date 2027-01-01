"""The author owns the questions, evidence choices, sequence and falsifiers.
No author input can supply amounts, ledger cells, chart operands or reviews."""

import hashlib
import json
import re
from pathlib import Path
from decimal import Decimal
import fin_intake as fi
from author_evidence import build

SCHEMA = "financials.author_plan.v1"


def digest(value):
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def read_evidence(ledger):
    source = ledger["source"]
    path = fi.ROOT / source["source_path"]
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    if sha != source["original_bytes_sha256"] or sha != ledger["issuer"]["filing_sha256"]:
        raise ValueError("AUTHOR_PDF_DRIFT")
    with fi.pymupdf().open(path) as doc:
        return build(doc, ledger)


def material(ledger):
    import analysis_workbook as workbook

    book = workbook.build(ledger)
    ids = set(workbook.material_ids(book))
    return {x["id"]: x for x in book["tensions"] if x["id"] in ids}


def decisions(ledger, brief, plan, thesis):
    # Never inherit the automatic writer's interpretation of a HIGH tension.
    issues = material(ledger)
    chosen = plan.get("priorities", {})
    if not isinstance(chosen, dict) or chosen.keys() != issues.keys():
        raise ValueError("AUTHOR_MATERIAL_COVERAGE")
    pages = {x["page"] for x in plan["reading"]}
    for key, lead in issues.items():
        item = chosen[key]
        if (
            set(item) != {"anchor", "decision", "reason"}
            or item["anchor"] not in lead["source_fact_keys"]
        ):
            raise ValueError("AUTHOR_PRIORITY_ANCHOR " + key)
        anchor = item["anchor"]
        if ledger["facts"][anchor]["page"] not in pages:
            raise ValueError("AUTHOR_PRIORITY_UNREAD " + key)
        why = prose(item["reason"])
        if item["decision"] not in ("thesis", "support", "defer", "immaterial") or len(why) < 12:
            raise ValueError("AUTHOR_PRIORITY_DECISION " + key)
        entry = dict(decision=item["decision"], reason=why, anchor=anchor)
        if item["decision"] in ("thesis", "support"):
            entry.update(thesis_id=thesis["id"])
            if not set(lead["source_fact_keys"]).intersection(thesis["source_fact_keys"]):
                raise ValueError("AUTHOR_UNRELATED_PRIORITY " + key)
        brief["workbook_review"][key] = entry
    if issues and not any(x["decision"] == "thesis" for x in chosen.values()):
        raise ValueError("AUTHOR_MATERIAL_THESIS")


def components(data):
    return data.get("trace", {}).get("components", {})


def component_review(plan, data):
    required = components(data)
    chosen = plan.get("components", {})
    if not isinstance(chosen, dict) or chosen.keys() != required.keys():
        raise ValueError("AUTHOR_COMPONENT_COVERAGE")
    for anchor, row in required.items():
        choice = chosen[anchor]
        expected = "explain" if row["parent"] else "limit"
        if (
            not isinstance(choice, dict)
            or set(choice) != {"decision", "figure", "reason"}
            or choice["decision"] != expected
            or len(prose(choice["reason"])) < 12
        ):
            raise ValueError("AUTHOR_COMPONENT_DECISION " + anchor)
        figure = choice["figure"]
        token = "[quote:evidence_detail_" + anchor + "]"
        if (
            figure not in plan["order"]
            or token not in plan["figures"].get(figure, {}).get("analysis", "")
            or (row.get("panel") and row["panel"] not in plan["panels"].get(figure, []))
        ):
            raise ValueError("AUTHOR_COMPONENT_EXHIBIT " + anchor)
        # An unresolved account can appear only through the source-bound limitation,
        # never as a new explanation invented in the authored copy.
        if not row["parent"] and row["name"]:
            narrative = {k: v for k, v in plan.items() if k not in ("components", "reading", "limits")}
            if row["name"] in fi.squash(json.dumps(narrative, ensure_ascii=False)):
                raise ValueError("AUTHOR_COMPONENT_UNSUPPORTED " + anchor)
        reads = [(x["page"], fi.squash(x["excerpt"])) for x in plan["reading"]]
        refs = [(row["statement"]["page"], row["name"])]
        if "explanation" in row:
            why = row["explanation"]["row"]
            refs.extend([(why["page"], row["name"]), (why["page"], why["text"][-1])])
        if not all(any(p == page and text in excerpt for p, excerpt in reads) for page, text in refs):
            raise ValueError("AUTHOR_COMPONENT_UNREAD " + anchor)


def component_queue(base, data, plan=None):
    """Overlay research decisions on the queue. Never clear an original ledger blocker."""
    from delivery import write

    if not components(data):
        return
    path = base / "unmapped-priority.json"
    queue = json.loads(path.read_text())
    indexed = {x["id"]: x for x in queue}
    for anchor, row in components(data).items():
        if anchor not in indexed:
            raise ValueError("AUTHOR_COMPONENT_QUEUE " + anchor)
        indexed[anchor].update(
            materiality="HIGH",
            priority=1,
            full_label=row["name"],
            impact=row["reason"],
            values_yuan=row["values"],
            parent=(row["parent"] or {}).get("key"),
            decision=plan["components"][anchor] if plan else "PENDING",
        )
    write(path, sorted(queue, key=lambda x: (x["priority"], x["materiality"] != "HIGH")))


def scaffold(data, brief, draft, issues):
    return dict(
        schema=SCHEMA,
        pdf=data["pdf"],
        evidence=digest(data),
        author="AI",
        components={key: dict(figure="", decision="", reason="") for key in components(data)},
        priorities={key: dict(anchor="", reason="", decision="") for key in issues},
        question="",
        answer="",
        mechanism="",
        alternative="",
        test="",
        lead="",
        tradeoff="",
        challenge="",
        order=draft["order"],
        movements={},
        comparisons={},
        roles={},
        answers={},
        driver="",
        rival="",
        glance=[],
        metrics=[],
        reading=[],
        panels={},
        limits={},
        figures={},
        discussion=[],
    )


def discover(base, ledger, brief, draft):
    from delivery import write

    data = read_evidence(ledger)
    issues = material(ledger)
    component_queue(base, data)
    write(
        base / "author-options.json",
        dict(
            priorities=issues,
            components={
                k: dict(
                    name=x["name"],
                    reason=x["reason"],
                    panel=x.get("panel"),
                    quote="[quote:evidence_detail_" + k + "]",
                )
                for k, x in components(data).items()
            },
            arguments={c["id"]: c["terms"] for t in brief["theses"] for c in t["calculations"]},
            inventory=[
                dict(id=f["id"], question=f.get("question"), role=draft["roles"][f["id"]])
                for f in draft["new_figures"]
            ],
            panels={k: v["pages"] for k, v in data["panels"].items()},
        ),
    )
    write(base / "author-evidence.json", data)
    write(base / "author-plan.draft.json", scaffold(data, brief, draft, issues))
    write(base / "research-brief.baseline.json", brief)
    write(base / "v2-draft.baseline.json", draft)


def prose(text):
    if (
        not isinstance(text, str)
        or not text.strip()
        or "TODO" in text
        or re.search(r"\d", re.sub(r"\{\{\w+\}\}|\[(?:quote|[gypdGD]):\w+\]", "", text))
    ):
        raise ValueError("AUTHOR_TEXT_REQUIRES_BOUND_NUMBERS")
    return text


def comparisons(ledger, specs):
    """An author can choose additional ledger-backed questions without new chart code."""
    from author_evidence import changes, pair

    result = {}
    for name, keys in specs.items():
        prose(name)
        if len(set(keys)) != len(keys) or len(keys) < 2:
            raise ValueError("AUTHOR_COMPARISON_MEMBERS")
        items = [
            (ledger["facts"][key]["label"], *pair(ledger, key)) for key in keys if key in ledger["facts"]
        ]
        if len(set(x[0] for x in items)) != len(keys):
            raise ValueError("AUTHOR_COMPARISON_SCOPE")
        pages = [ledger["facts"][key + suffix]["page"] for key in keys for suffix in ("", "_prior")]
        result[name] = changes(name + " · 各项按原表方向，勿加总", items, pages)
    return result


def add_movements(ledger, thesis, claims, movements):
    from research_capabilities import pair_ok
    from research_evidence import evaluate_calculation

    for name, terms in movements.items():
        if (
            not re.fullmatch("author_[a-z_]+", name)
            or name in claims
            or not terms
            or any(
                type(sign) != int or sign not in (-1, 1) or not pair_ok(ledger, k) for k, sign in terms
            )
            or len({k for k, _ in terms}) != len(terms)
        ):
            raise ValueError("AUTHOR_MOVEMENT_BASIS")
        expr = [[k + s, sign * m] for k, sign in terms for s, m in (("", 1), ("_prior", -1))]
        value = sum(Decimal(ledger["facts"][k]["yuan"]) * factor for k, factor in expr)
        calc = dict(id=name, type="FLOW_YOY_DELTA", terms=expr, expected_yuan=str(value))
        evaluate_calculation(ledger, calc)
        thesis["calculations"].append(calc)
        thesis["source_fact_keys"] = list(
            dict.fromkeys(thesis["source_fact_keys"] + [k for k, _ in expr])
        )
        claims[name] = dict(expression=expr, scale=100000000, signed=True, decimals=2)


def validate(plan, data):
    required = set(
        "schema pdf evidence author question challenge answer mechanism alternative test tradeoff lead driver rival priorities metrics order glance reading panels figures discussion".split()
    )
    optional = set("metric roles movements comparisons limits answers components reader_lens evidence_first".split())
    if not required <= plan.keys() or plan.keys() - required - optional:
        raise ValueError("AUTHOR_PLAN_FIELDS")
    if (
        any(
            not isinstance(plan.get(k), list)
            for k in ("metrics", "order", "glance", "reading", "discussion")
        )
        or any(
            not isinstance(plan.get(k, {}), dict)
            for k in (
                "panels",
                "figures",
                "priorities",
                "movements",
                "comparisons",
                "limits",
                "roles",
                "answers",
            )
        )
        or any(
            not isinstance(x, dict) or set(x) != {"why", "page", "excerpt", "question", "boundary"}
            for x in plan["reading"]
        )
        or any(
            not isinstance(x, dict)
            or set(x) != {"title", "after", "body"}
            or not isinstance(x["body"], list)
            for x in plan["discussion"]
        )
    ):
        raise ValueError("AUTHOR_PLAN_SHAPE")
    if (
        plan.get("schema") != SCHEMA
        or plan.get("author") != "AI"
        or plan.get("pdf") != data["pdf"]
        or plan.get("evidence") != digest(data)
    ):
        raise ValueError("AUTHOR_EVIDENCE_DRIFT")
    for name in ("question", "answer", "mechanism", "alternative", "test", "tradeoff", "challenge"):
        prose(plan.get(name))
    if (
        not plan["question"].endswith("？")
        or len({plan[k] for k in ("answer", "alternative", "test")}) != 3
    ):
        raise ValueError("AUTHOR_ARGUMENT")
    if "weight_boundary" in data.get("quotes", {}) and not any(
        "[quote:evidence_weight_boundary]" in line for note in plan["discussion"] for line in note["body"]
    ):
        raise ValueError("AUTHOR_WEIGHT_CONFLICT_UNDISCLOSED")
    component_review(plan, data)
    used = [k for group in plan["panels"].values() for k in group]
    extra = set(plan.get("comparisons", {}))
    if (
        extra.intersection(data["panels"])
        or len(used) != len(set(used))
        or set(used) != set(data["panels"]) | extra
    ):
        raise ValueError("AUTHOR_EVIDENCE_UNASSIGNED")
    if (
        not plan["reading"]
        or not plan["discussion"]
        or not plan["glance"]
        or not any(plan["figures"].values())
    ):
        raise ValueError("AUTHOR_READING_REQUIRED")
    for item in plan["reading"]:
        prose(item["why"])
        if not item["excerpt"] or type(item["page"]) != int:
            raise ValueError("AUTHOR_PAGE_REQUIRED")
    pages = {x["page"] for x in plan["reading"]}
    if any(not pages.intersection(p["pages"]) for p in data["panels"].values()):
        raise ValueError("AUTHOR_PANEL_NOT_READ")
    if not data["panels"] and not plan.get("limits"):
        raise ValueError("AUTHOR_EVIDENCE_BOUNDARY")


def bind(ledger, brief, draft, plan, data):
    """Edit the source-bound research brief first, then resolve the visual choices."""
    validate(plan, data)
    from research_depth import check_story

    check_story(
        [plan[x] for x in ("answer", "mechanism", "alternative", "discussion", "figures", "glance")]
    )
    selection = brief["editorial_selection"]
    thesis = next(t for t in brief["theses"] if t["id"] == selection["lead_thesis_id"])
    add_movements(ledger, thesis, draft["article"]["quantified_claims"], plan.get("movements", {}))
    decisions(ledger, brief, plan, thesis)
    calcs = {c["id"]: c for c in thesis["calculations"]}
    if plan["driver"] not in calcs or plan["rival"] not in calcs or plan["driver"] == plan["rival"]:
        raise ValueError("AUTHOR_UNBOUND_ARGUMENT")
    driver, rival = [calcs[plan[x]] for x in ("driver", "rival")]
    if thesis["next_disclosure_test"]["baseline_calc"] != plan["driver"]:
        current = [[key, s] for key, s in driver["terms"] if not key.endswith("_prior")]
        if not current or driver["type"] != "FLOW_YOY_DELTA":
            raise ValueError("AUTHOR_REQUIRES_MATCHING_FALSIFIER")
        thesis["next_disclosure_test"].update(
            baseline_calc=driver["id"],
            metric_terms=current,
            metric=prose(plan.get("metric")),
            baseline_yuan=driver["expected_yuan"],
            operator="LE" if Decimal(driver["expected_yuan"]) > 0 else "GE",
        )
    thesis.update(
        question=plan["question"],
        conclusion=plan["answer"],
        mechanism=plan["mechanism"],
        strongest_alternative=plan["alternative"],
        argument=dict(driver=driver["id"], rival=rival["id"]),
        discriminating_evidence=dict(
            status="SOURCE_FACTS", source_fact_keys=[k for k, _ in rival["terms"]]
        ),
    )
    stem = thesis["next_disclosure_test"]
    stem["falsifies_when"] = plan["test"]
    brief["question_review"]["Q8"]["answer"] = plan["test"]
    for item in selection["candidates"]:
        if item["decision"] == "lead":
            item.update(
                question=plan["question"],
                rationale=plan["mechanism"],
                source_fact_keys=[k for k, _ in driver["terms"]],
            )
    selection["lead_exhibit"].update(
        figure_id=plan["lead"],
        answer=plan["answer"],
        alternative=plan["alternative"],
        tradeoff=plan["tradeoff"],
    )
    figures = {x["id"]: x for x in draft["new_figures"]}
    order = plan["order"]
    if (
        len(order) < 2
        or len(order) != len(figures)
        or set(order) != set(figures)
        or order[1] != plan["lead"]
        or set(plan["panels"]) - figures.keys()
        or set(plan["figures"]) - figures.keys()
    ):
        raise ValueError("AUTHOR_EXHIBIT_COVERAGE")
    for fid, v in plan.get("evidence_first", {}).items():
        if (fid not in figures or not isinstance(v, dict) or set(v) != {"source","match","columns","label","reference"} or
            v["source"] not in {"author","operating"} or not isinstance(v["columns"],list)
            or len(set(v["columns"])) != len(v["columns"]) or len(v["columns"]) < 2 or not v["match"].strip()):
            raise ValueError("AUTHOR_PRIMARY_EVIDENCE_SHAPE")
        for field in ("reference","label"):
            prose(v[field])
    draft["order"] = order
    if any(not x.get("body") or x["after"] not in order + ["end"] for x in plan["discussion"]):
        raise ValueError("AUTHOR_DISCUSSION_ANCHOR")
    comparisons(ledger, plan.get("comparisons", {}))
    if "reader_lens" in plan:
        from reader_lens import values
        values(ledger, plan["reader_lens"])
        for field in ("headline", "boundary"):
            prose(plan["reader_lens"][field])
    article = draft["article"]
    seen = set()
    with fi.pymupdf().open(fi.ROOT / ledger["source"]["source_path"]) as doc:
        for i, note in enumerate(plan["reading"]):
            n = note["page"]
            raw = note["excerpt"]
            if (
                not 1 <= n <= len(doc)
                or len(fi.squash(raw)) < 8
                or fi.squash(raw) not in fi.squash(doc[n - 1].get_text())
            ):
                raise ValueError("AUTHOR_READING_DRIFT")
            if (n, raw) in seen:
                raise ValueError("AUTHOR_READING_DUPLICATE")
            seen.add((n, raw))
            # Use only author-selected passages; never accept replacement numbers.
            for mode in ("passage", "quarterly_rate"):
                key = f"{mode}_{i}"
                if any(f"[quote:{key}]" in v for f in plan["figures"].values() for v in f.values()):
                    article.setdefault("source_quotes", {})[key] = dict(page=n, text=raw, mode=mode)
            article["notes"].append(
                dict(
                    theme=prose(note["question"]),
                    pages=[n],
                    finding=note["why"],
                    boundary=prose(note["boundary"]),
                )
            )
    if set(plan.get("answers", {})) - {x["theme"] for x in article["notes"]}:
        raise ValueError("AUTHOR_UNKNOWN_RESEARCH_QUESTION")
    for note in article["notes"]:
        if note["theme"] in plan.get("answers", {}):
            idx = article["notes"].index(note)
            text = prose(plan["answers"][note["theme"]])
            note.update(
                finding=text,
                pages=sorted(
                    set(note["pages"])
                    | {
                        n["page"]
                        for n in plan["reading"]
                        if n["why"] in text or n["question"] == note["theme"]
                    }
                ),
            )
            q = brief["question_review"].get("Q" + str(idx + 1))
            if q:
                q["answer"] = text
    for ident, overrides in plan["figures"].items():
        if set(overrides) - {"question", "analysis", "takeaway", "counter", "trend", "nav"}:
            raise ValueError("AUTHOR_OPERANDS_IMMUTABLE")
        figures[ident].update({k: prose(v) for k, v in overrides.items()})
    for ident, role in plan.get("roles", {}).items():
        old = draft["roles"].get(ident)
        if (ident not in figures or not ((role == "secondary" and old == "reference")
                or (role == "reference" and old == "secondary" and ident != plan["lead"]))):
            raise ValueError("AUTHOR_ROLE_DEMOTION")
        # References stay in the article, source coverage and final review.
        draft["roles"][ident] = role
    for key in plan.get("limits", {}):
        article["notes"].append(
            dict(
                theme=prose(key),
                finding=prose(plan["limits"][key]),
                pages=[x["page"] for x in plan["reading"]],
                boundary="未核实，不作定量判断。",
            )
        )
    if len(plan["metrics"]) != 3:
        raise ValueError("AUTHOR_METRICS")
    article.update(
        title=plan["question"],
        deck=plan["answer"],
        metrics=[dict(label=prose(n), value=prose(v), context=prose(c)) for n, v, c in plan["metrics"]],
        thesis=dict(
            title=prose(plan["challenge"]),
            body=plan["mechanism"] + "替代解释是，" + plan["alternative"],
        ),
        essays=[
            dict(
                id="author-" + str(i),
                eyebrow="证据与边界",
                title=prose(x["title"]),
                after=x["after"],
                paragraphs=[prose(y) for y in x["body"]],
            )
            for i, x in enumerate(plan["discussion"])
        ]
        + [
            dict(
                id="challenge",
                eyebrow="下期验证",
                title="下一期，哪些证据会改变结论？",
                after="end",
                paragraphs=[plan["test"]],
            )
        ],
    )
    article.pop("title_lines", None)
    draft["glance"] = [prose(v) for v in plan["glance"]]
    # The independent gate also binds the resolved brief and artifact. No review fields in this API.
    brief["author_research"] = dict(
        schema=SCHEMA, plan_sha256=digest(plan), evidence=digest(data), reading=plan["reading"]
    )
    if components(data):
        brief["author_research"]["components"] = plan["components"]
    draft["author_plan"] = plan
    brief["author_research"]["draft"] = digest(draft)


def replay(ledger, brief, draft):
    if not draft.get("author_plan") or not brief.get("author_research"):
        raise ValueError("AUTHOR_BRIEF_PLAN_REQUIRED")
    plan = draft["author_plan"]
    data = read_evidence(ledger)
    validate(plan, data)
    if plan.get("components", {}) != brief["author_research"].get("components", {}):
        raise ValueError("AUTHOR_COMPONENT_DECISION_DRIFT")
    if brief.get("author_research", {}).get("plan_sha256") != digest(plan):
        raise ValueError("AUTHOR_PLAN_DRIFT")
    if brief["author_research"]["evidence"] != digest(data) or brief["author_research"][
        "draft"
    ] != digest(draft):
        raise ValueError("AUTHOR_COMPOSITION_DRIFT")
    data["panels"].update(comparisons(ledger, plan.get("comparisons", {})))
    return data


def apply(base, ledger, brief, draft, path):
    from delivery import write

    data = read_evidence(ledger)
    try:
        plan = json.loads(Path(path).read_text())
    except (OSError, ValueError) as exc:
        raise ValueError("AUTHOR_PLAN_UNREADABLE") from exc
    if not isinstance(plan, dict):
        raise ValueError("AUTHOR_PLAN_FIELDS")
    bind(ledger, brief, draft, plan, data)
    component_queue(base, data, plan)
    write(base / "author-evidence.json", data)
    write(base / "author-plan.json", plan)
    write(base / "research-brief.json", brief)


def quarterly_rate(text, excerpt, period):
    """Read a percent row under explicit quarter/YTD headers with signed BP changes."""
    year, suffix = period[:4], period[4:]
    end = {"H1": 6, "9M": 9, "FY": 12}.get(suffix)
    row = fi.squash(excerpt)
    source = fi.squash(text)
    header = (f"{year}年{end-2}-{end}月本报告期较上年同期增减（%）"
              f"{year}年1-{end}月年初至报告期末较上年同期增减（%）") if end else ""
    match = re.fullmatch(r"([一-鿿]+)(\d+\.\d+)(上升|下降)(\d+)BP(\d+\.\d+)(上升|下降)(\d+)BP", row)
    before = source.partition(row)[0]
    if (not header or not match or source.count(row) != 1 or before.count(header) != 1
            or "盈利能力指标（%）" not in before.split(header)[1]):
        raise ValueError("AUTHOR_RATE_PERIOD_OR_UNIT")
    label, q, qdir, qbp, cumulative, cdir, cbp = match.groups()
    return (f"{year}年1至{end}月{label}{cumulative}%，同比{cdir}{cbp}个基点；"
            f"其中第{end//3}季度单季{q}%，同比{qdir}{qbp}个基点")


def financing_offset(ledger):
    """Gross cash flows, not debt-stock changes. Never assume absent lines are zero."""
    from author_evidence import pair

    keys = ("borrow_cash", "debt_repay", "equity_raise_cash", "dividend_interest",
            "other_fin_pay", "fin_inflow", "fin_outflow", "cff")
    loan, repay, equity, dist, other, incoming, outgoing, net = (pair(ledger, k)[0] for k in keys)
    if (min(loan, repay, equity, dist, other) < 0 or loan + equity != incoming
            or repay + dist + other != outgoing or incoming - outgoing != net):
        raise ValueError("AUTHOR_FINANCING_GROSS_DRIFT")
    pages = sorted({ledger["facts"][k]["page"] for k in keys})
    unit = 100000000
    return (f"筹资流入{incoming/unit:.2f}亿元，流出{outgoing/unit:.2f}亿元。"
            f"借款{loan/unit:.2f}亿减去还本{repay/unit:.2f}亿，净借入{(loan-repay)/unit:.2f}亿。"
            f"吸收投资{equity/unit:.4f}亿，分配股利、利润或偿付利息支付{dist/unit:.4f}亿，"
            f"两项相抵为{(equity-dist)/unit:+.4f}亿，另有其他筹资支付{other/unit:.4f}亿。"
            f"筹资净额为{net/unit:.2f}亿元（原件第{'、'.join(map(str, pages))}页）。"), pages
