"""Tie-out checks: three-statement integrity, breakdown closure, provenance.

Every check returns a dict with ``status`` in PASS / FAIL / WARN / SKIP /
EXPLAINED.  A residual is never plugged into an "other" line: a FAIL must be
fixed in the ledger (wrong column, sign, unit, missing line) or explicitly
explained with a page reference in ``ledger.check_overrides``.
"""
from __future__ import annotations

from decimal import Decimal

from . import taxonomy
from .ledger import Ledger, D

CORE_FLOW = ["revenue", "operating_profit", "pretax_income", "income_tax", "net_income", "ni_parent", "cfo"]
CORE_STOCK = ["cash", "total_assets", "total_liabilities", "total_equity"]


def _sum(ld: Ledger, terms, role):
    vals, used, missing = Decimal(0), [], []
    for key, sgn in terms:
        v = ld.get(key, role)
        if v is None:
            missing.append(key)
            continue
        vals += sgn * v
        used.append((key, sgn, str(v)))
    return vals, used, missing


def _row(cid, title, role_label, lhs, rhs, n_terms, ld, used=None, missing=None, fail_status="FAIL"):
    tol = ld.rounding() * max(2, n_terms)
    res = lhs - rhs
    ok = abs(res) <= tol
    return {"id": cid, "title": title, "period": role_label, "status": "PASS" if ok else fail_status,
            "lhs": str(lhs), "rhs": str(rhs), "residual": str(res), "tolerance": str(tol),
            "terms": used or [], "missing": missing or []}


def identity(ld, cid, title, role, left_key, right_terms, min_terms=1, fail_status="FAIL"):
    lab = ld.period(role)
    lhs = ld.get(left_key, role)
    rhs, used, missing = _sum(ld, right_terms, role)
    if lab is None or lhs is None or len(used) < min_terms or (missing and len(right_terms) <= 3):
        return {"id": cid, "title": title, "period": lab, "status": "SKIP",
                "reason": f"missing {left_key if lhs is None else ','.join(missing) or 'terms'}"}
    return _row(cid, title, lab, lhs, rhs, len(used) + 1, ld, used, missing, fail_status)


def run(ld: Ledger) -> list[dict]:
    out: list[dict] = []
    std = ld.data["entity"].get("standard", "CAS")
    flow_roles = [r for r in ("cur", "prior") if r in ld.roles]
    stock_roles = [r for r in ("bs_cur", "bs_prior") if r in ld.roles]

    for r in stock_roles:
        out.append(identity(ld, f"bs_identity@{r}", "资产 = 负债 + 所有者权益", r, "total_assets",
                            [("total_liabilities", 1), ("total_equity", 1)]))
        out.append(identity(ld, f"bs_le_total@{r}", "负债和权益总计 = 资产总计", r, "total_liabilities_equity",
                            [("total_assets", 1)]))
        out.append(identity(ld, f"equity_split@{r}", "权益 = 归母 + 少数股东", r, "total_equity",
                            [("equity_parent", 1), ("minority_interest", 1)]))
        out.append(identity(ld, f"assets_split@{r}", "资产 = 流动 + 非流动", r, "total_assets",
                            [("current_assets", 1), ("noncurrent_assets", 1)]))
        out.append(identity(ld, f"liab_split@{r}", "负债 = 流动 + 非流动", r, "total_liabilities",
                            [("current_liabilities", 1), ("noncurrent_liabilities", 1)]))

    for r in flow_roles:
        out.append(identity(ld, f"gross_profit@{r}", "毛利 = 收入 − 营业成本", r, "gross_profit",
                            [("revenue", 1), ("cogs", -1)]))
        # operating chain: only meaningful when most members are present
        chain_status = "FAIL" if std == "CAS" else "WARN"
        out.append(identity(ld, f"operating_chain@{r}", "营业利润 = 收入 − 成本费用 ± 其他损益", r,
                            "operating_profit", taxonomy.OPERATING_CHAIN, min_terms=4, fail_status=chain_status))
        if std == "CAS":
            out.append(identity(ld, f"pretax_chain@{r}", "利润总额 = 营业利润 + 营业外收支", r, "pretax_income",
                                [("operating_profit", 1), ("nonop_income", 1), ("nonop_expense", -1)], min_terms=1))
        out.append(identity(ld, f"net_income@{r}", "净利润 = 利润总额 − 所得税", r, "net_income",
                            [("pretax_income", 1), ("income_tax", -1)]))
        out.append(identity(ld, f"ni_split@{r}", "净利润 = 归母 + 少数股东", r, "net_income",
                            [("ni_parent", 1), ("ni_minority", 1)]))
        out.append(identity(ld, f"cash_roll@{r}", "期末现金 = 期初 + 净增加", r, "cash_end",
                            [("cash_begin", 1), ("net_change_cash", 1)]))
        out.append(identity(ld, f"cash_flow_sum@{r}", "净增加 = 经营 + 投资 + 筹资 + 汇率", r, "net_change_cash",
                            [("cfo", 1), ("cfi", 1), ("cff", 1), ("fx_effect", 1)], min_terms=3))
        recon = ld.cfo_recon(r)
        if recon and ld.get("net_income", r) is not None and ld.get("cfo", r) is not None:
            s = ld.get("net_income", r) + sum(D(x["v"]) for x in recon)
            out.append(_row(f"cfo_recon@{r}", "经营现金 = 净利润 + 全部间接法调节项", ld.period(r),
                            ld.get("cfo", r), s, len(recon) + 1, ld,
                            [("net_income", 1, str(ld.get("net_income", r)))] +
                            [(x["label"], 1, x["v"]) for x in recon]))

    for b in ld.breakdowns():
        role = b.get("period", "cur")
        lab = ld.period(role)
        if not b.get("complete", False):
            out.append({"id": f"breakdown:{b['id']}", "title": f"分项闭合：{b.get('title', b['id'])}", "period": lab,
                        "status": "SKIP", "reason": "breakdown declared incomplete (not mutually exclusive or partial)"})
            continue
        tot = b.get("total", {})
        rnd = D(b["rounding"]) if b.get("rounding") else None
        for col, total_key in (("revenue", "revenue"), ("cost", "cogs"), ("revenue_prior", None), ("cost_prior", None)):
            vals = [D(x.get(col)) for x in b["rows"] if x.get(col) is not None]
            if not vals or len(vals) != len(b["rows"]):
                continue
            if col in tot:
                target = D(tot[col])
            elif total_key:
                target = ld.get(total_key, role)
            else:
                target = ld.get("revenue" if col == "revenue_prior" else "cogs", "prior")
            if target is None:
                continue
            row = _row(f"breakdown:{b['id']}:{col}", f"分项闭合：{b.get('title', b['id'])}·{col}",
                       ld.period("prior") if col.endswith("_prior") else lab, target, sum(vals), len(vals) + 1, ld)
            if rnd is not None:  # breakdown printed in rounded units (e.g. 亿元 to 2 dp)
                tol = rnd * (len(vals) + 1)
                row["tolerance"] = str(tol)
                row["status"] = "PASS" if abs(target - sum(vals)) <= tol else "FAIL"
            out.append(row)
    for c in ld.data.get("components", []):
        tk = c.get("total_key")
        for col, role in (("cur", "bs_cur"), ("prior", "bs_prior")):
            vals = [D(x.get(col)) for x in c["rows"] if x.get(col) is not None]
            if tk and vals and len(vals) == len(c["rows"]) and ld.get(tk, role) is not None:
                out.append(_row(f"component:{c['id']}:{col}", f"构成闭合：{c.get('title', c['id'])}", ld.period(role),
                                ld.get(tk, role), sum(vals), len(vals) + 1, ld))

    # provenance: every disclosed number must point to a page
    missing_pages = [f"{k}@{p}" for k, per in ld.data["facts"].items() for p, f in per.items()
                     if f.get("basis", "DISCLOSED") == "DISCLOSED" and not f.get("page")]
    out.append({"id": "provenance", "title": "每个披露数字均有原文页码", "period": "*",
                "status": "PASS" if not missing_pages else "FAIL", "missing": missing_pages[:30],
                "count_missing": len(missing_pages)})
    # coverage of the core set
    miss = [f"{k}@{r}" for k in CORE_FLOW for r in flow_roles if not ld.has(k, r)]
    miss += [f"{k}@{r}" for k in CORE_STOCK for r in stock_roles if not ld.has(k, r)]
    out.append({"id": "core_coverage", "title": "核心科目两期齐全", "period": "*",
                "status": "PASS" if not miss else "WARN", "missing": miss})
    # magnitude sanity (unit / scale errors)
    rev = ld.get("revenue")
    if rev is not None and ld.get("total_assets", "bs_cur"):
        ratio = ld.get("total_assets", "bs_cur") / rev if rev else None
        bad = rev <= 0 or (ratio is not None and (ratio > 500 or ratio < Decimal("0.002")))
        out.append({"id": "scale_sanity", "title": "收入与资产量级一致（单位/千元/百万元未混用）", "period": "*",
                    "status": "WARN" if bad else "PASS", "ratio_assets_to_revenue": str(ratio)})

    overrides = ld.data.get("check_overrides", {})
    for row in out:
        ov = overrides.get(row["id"])
        if ov and row["status"] in ("FAIL", "WARN"):
            if not ov.get("reason") or not ov.get("page"):
                row["override_rejected"] = "override needs reason and page"
            else:
                row["status"] = "EXPLAINED"
                row["explanation"] = ov
    return out


def summary(rows) -> dict:
    c = {}
    for r in rows:
        c[r["status"]] = c.get(r["status"], 0) + 1
    return {"counts": c, "blocking": [r["id"] for r in rows if r["status"] == "FAIL"]}
