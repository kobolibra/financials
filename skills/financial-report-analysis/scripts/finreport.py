#!/usr/bin/env python3
"""finreport — deterministic pipeline for professional financial-report analysis.

    probe          PDF → pages/, probe.json (type, standard, language, unit, statement pages)
    rows           print reconstructed table rows of one PDF page
    draft          statement pages → draft ledger facts (taxonomy matching; review before use)
    import-ashare  legacy A-share source-ledger.json → finkit ledger
    merge          add note facts / breakdowns / series / market data to a ledger (no silent overwrite)
    check          tie-out checks (exit 1 on FAIL)
    metrics        metric table (or --json)
    workbook       ranked research leads + analysis.draft.json
    render         ledger + analysis → report.html (+ .manifest.json)
    qa             static + browser gates, screenshots, PDF
    build          check → workbook → render → qa for a dossier folder

Run from anywhere:  python skills/financial-report-analysis/scripts/finreport.py <cmd> ...
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from finkit import checks, extract, import_ashare, leads, qa, render  # noqa: E402
from finkit.fmt import Fmt  # noqa: E402
from finkit.ledger import Ledger  # noqa: E402
from finkit.metrics import Metrics  # noqa: E402


def cmd_check(a):
    ld = Ledger.load(a.ledger)
    rows = checks.run(ld)
    for r in rows:
        extra = r.get("residual") or r.get("reason") or (r.get("missing") and ",".join(r["missing"][:6])) or ""
        print(f"{r['status']:9} {r['id']:32} {extra}")
    s = checks.summary(rows)
    print("SUMMARY", json.dumps(s["counts"]), "BLOCKING:", s["blocking"] or "none")
    return 1 if s["blocking"] else 0


def cmd_metrics(a):
    ld = Ledger.load(a.ledger)
    mx = Metrics(ld)
    fm = Fmt(ld.lang, ld.currency, ld.get("revenue"))
    if a.json:
        Path(a.json).write_text(json.dumps({"metrics": mx.m, "analyses": mx.a}, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    for m in mx.m.values():
        u = m["unit"]
        v = fm.value(m["value"], u) if m["value"] is not None else "— (" + m.get("na", "") + ")"
        pr = fm.value(m.get("prior"), u) if m.get("prior") is not None else ""
        print(f"{m['id']:28} {v:>18} {pr:>14}  {m['zh']}")
    return 0


def cmd_workbook(a):
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    ls = leads.write(a.ledger, out)
    print(f"WORKBOOK {out / 'workbook.md'}  leads={len(ls)} high={sum(1 for x in ls if x['severity'] == 'HIGH')}")
    print(f"DRAFT    {out / 'analysis.draft.json'}  (copy to analysis.json and replace every TODO)")
    return 0


def cmd_render(a):
    man = render.render(a.ledger, a.analysis, a.out)
    print(json.dumps({k: man[k] for k in ("figures", "unresolved_macros", "checks")}, ensure_ascii=False, default=str))
    return 1 if man["unresolved_macros"] else 0


def cmd_qa(a):
    res = qa.run(a.analysis, a.html, Path(a.html).with_suffix(".manifest.json"), a.out, a.workbook, a.doc_type,
                 not a.no_browser, a.review)
    for g in res["static"]:
        print(f"{g['status']:5} {g['gate']:36} {g['detail'] if g['status'] != 'PASS' else ''}")
    if "browser" in res:
        for w, v in res["browser"]["viewports"].items():
            print(f"{v['status']:5} browser@{w:<5} overflow={v['overflow']} overlaps={len(v['overlaps'])} clipped={len(v['clipped'])} small={len(v['small'])}")
            for x in (v["overlaps"] + v["clipped"] + v["small"])[:8]:
                print("        ", x)
        print("PDF", res["browser"].get("pdf"))
    if "review" in res:
        print(f"{res['review']['status']:5} self_review {res['review']['detail']}")
    print("QA", res["status"], res["failing"])
    return 0 if res["status"] == "PASS" else 1


def cmd_build(a):
    d = Path(a.dossier)
    ld_path, an_path = d / "ledger.json", d / "analysis.json"
    out = d / "output"
    out.mkdir(exist_ok=True)
    rc = cmd_check(argparse.Namespace(ledger=ld_path))
    if rc:
        return rc
    leads.write(ld_path, d)
    html = out / "report.html"
    man = render.render(ld_path, an_path, html)
    print("RENDER", html, "figures", man["figures"], "unresolved", len(man["unresolved_macros"]))
    doc_type = Ledger.load(ld_path).data["document"].get("type", "interim")
    review = d / "review.json" if a.require_review else None
    return cmd_qa(argparse.Namespace(analysis=an_path, html=html, out=out / "qa", workbook=d / "workbook.json",
                                     doc_type=doc_type, no_browser=a.no_browser, review=review))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = p.add_subparsers(dest="cmd", required=True)
    s = sp.add_parser("probe"); s.add_argument("pdf"); s.add_argument("--out", required=True)
    s = sp.add_parser("rows"); s.add_argument("pdf"); s.add_argument("page", type=int)
    s = sp.add_parser("draft"); s.add_argument("pdf"); s.add_argument("--pages", required=True)
    s.add_argument("--periods", required=True); s.add_argument("--scale", default="1"); s.add_argument("--out", required=True)
    s = sp.add_parser("import-ashare"); s.add_argument("src"); s.add_argument("out")
    s = sp.add_parser("merge"); s.add_argument("ledger"); s.add_argument("additions"); s.add_argument("--out")
    s = sp.add_parser("check"); s.add_argument("ledger")
    s = sp.add_parser("metrics"); s.add_argument("ledger"); s.add_argument("--json")
    s = sp.add_parser("workbook"); s.add_argument("ledger"); s.add_argument("--out", required=True)
    s = sp.add_parser("render"); s.add_argument("ledger"); s.add_argument("analysis"); s.add_argument("out")
    s = sp.add_parser("qa"); s.add_argument("analysis"); s.add_argument("html"); s.add_argument("--out", required=True)
    s.add_argument("--workbook"); s.add_argument("--doc-type", default="interim"); s.add_argument("--no-browser", action="store_true")
    s.add_argument("--review")
    s = sp.add_parser("build"); s.add_argument("dossier"); s.add_argument("--no-browser", action="store_true")
    s.add_argument("--require-review", action="store_true")
    a = p.parse_args(argv)
    if a.cmd == "probe":
        info = extract.probe(a.pdf, a.out)
        print(json.dumps({k: info[k] for k in ("sha256", "pages", "language", "report_type", "standard", "unit_hits", "statement_candidates")}, ensure_ascii=False, indent=1))
        return 0
    if a.cmd == "rows":
        for r in extract.rows(a.pdf, a.page):
            print(f"{r['label'][:48]:48} | " + " | ".join(r["numbers"]))
        return 0
    if a.cmd == "draft":
        res = extract.draft(a.pdf, [int(x) for x in a.pages.split(",")], a.periods.split(","), a.scale)
        Path(a.out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"DRAFT facts={len(res['facts'])} unmatched_rows={len(res['unmatched_rows'])} → {a.out}")
        return 0
    if a.cmd == "import-ashare":
        out = import_ashare.main(a.src, a.out)
        print(f"IMPORTED facts={len(out['facts'])} breakdowns={len(out['breakdowns'])} → {a.out}")
        return 0
    if a.cmd == "merge":
        from finkit.ledger import merge
        base = json.loads(Path(a.ledger).read_text(encoding="utf-8"))
        add = json.loads(Path(a.additions).read_text(encoding="utf-8"))
        merged = merge(base, add)
        Ledger(merged)  # validate
        Path(a.out or a.ledger).write_text(json.dumps(merged, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"MERGED → {a.out or a.ledger}")
        return 0
    return {"check": cmd_check, "metrics": cmd_metrics, "workbook": cmd_workbook, "render": cmd_render,
            "qa": cmd_qa, "build": cmd_build}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
