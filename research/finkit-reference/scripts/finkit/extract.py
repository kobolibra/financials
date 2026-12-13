"""Generic filing intake for any company / standard / language.

    probe   PDF → per-page text, SHA-256, language, report type, standard, unit hints,
            and ranked candidate pages for the primary statements
    rows    one page → reconstructed table rows "label | n1 | n2 ..." (words grouped by y)
    draft   statement pages → draft ledger facts by matching row labels to the
            canonical taxonomy (zh/en synonyms).  ALWAYS reviewed by the analyst:
            the draft is a starting point, the checks module is the judge.

For A-share PDFs prefer the proven CAS extractor (see import_ashare.py).
"""
from __future__ import annotations

import hashlib
import json
import re
from decimal import Decimal
from pathlib import Path

from . import taxonomy

NUM = re.compile(r"^\(?-?[\d,]+(?:\.\d+)?\)?%?$")
TYPE_PATTERNS = [  # order matters: "半年度报告" contains "年度报告"
    ("prospectus", r"招股说明书|招股意向书|Prospectus|Offering Circular"),
    ("interim", r"半年度报告|中期报告|半年報|中期報告|Interim Report|Half[- ]Year(ly)? Report|Form 6-K.*interim"),
    ("quarterly", r"第一季度报告|第三季度报告|季度报告|Quarterly Report|Form 10-Q|FORM 10-Q"),
    ("annual", r"(?<!半)年度报告|年報|Annual Report|Form 10-K|FORM 10-K|Form 20-F|FORM 20-F"),
]
STD_PATTERNS = [("CAS", r"企业会计准则"), ("HKFRS", r"Hong Kong Financial Reporting Standards|香港财务报告准则|香港財務報告準則"),
                ("IFRS", r"International Financial Reporting Standards|IFRS|国际财务报告准则|國際財務報告準則"),
                ("US_GAAP", r"U\.S\. GAAP|US GAAP|generally accepted accounting principles in the United States")]
UNIT_PATTERNS = [("1", r"单位[:：]\s*(人民币)?元(?!\s*千|\s*万)"), ("1000", r"(人民币)?千元|RMB'000|RMB’000|HK\$'000|in thousands|\$'000|US\$'000"),
                 ("10000", r"单位[:：]\s*(人民币)?万元"), ("1000000", r"百万元|in millions|RMB million|US\$ million|\$ in millions")]
STATEMENTS = {
    "IS": r"合并利润表|合并損益表|綜合損益表|CONSOLIDATED STATEMENTS? OF (PROFIT OR LOSS|INCOME|OPERATIONS|COMPREHENSIVE INCOME)|Consolidated (Income Statement|Statement of Profit or Loss)",
    "BS": r"合并资产负债表|綜合財務狀況表|CONSOLIDATED (BALANCE SHEETS?|STATEMENTS? OF FINANCIAL POSITION)|Consolidated (Balance Sheet|Statement of Financial Position)",
    "CF": r"合并现金流量表|綜合現金流量表|CONSOLIDATED STATEMENTS? OF CASH FLOWS|Consolidated (Cash Flow Statement|Statement of Cash Flows)",
    "SEG": r"分部信息|分产品|分地区|主营业务分行业|SEGMENT (INFORMATION|REPORTING)|Segment information|Revenue by (segment|geograph)",
    "NONREC": r"非经常性损益|Non-GAAP|non-recurring",
}


def sha256(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_number(tok: str) -> Decimal | None:
    t = tok.strip().replace(",", "").replace("，", "")
    if t in ("", "-", "—", "–", "/"):
        return None
    neg = t.startswith("(") and t.endswith(")") or t.startswith("-") or t.startswith("−")
    t = t.strip("()").lstrip("-−")
    try:
        v = Decimal(t)
    except Exception:
        return None
    return -v if neg else v


def _open(path):
    try:
        import pymupdf as fitz
    except ImportError:  # older PyMuPDF
        import fitz
    return fitz.open(path)


def probe(pdf, outdir) -> dict:
    with open(pdf, "rb") as fh:
        if fh.read(5) != b"%PDF-":
            raise ValueError(f"{pdf} is not a PDF (blocked download / HTML page?) - fetch the original filing")
    out = Path(outdir)
    (out / "pages").mkdir(parents=True, exist_ok=True)
    doc = _open(pdf)
    texts = []
    for i, page in enumerate(doc, 1):
        t = page.get_text("text")
        texts.append(t)
        (out / "pages" / f"p{i:03d}.txt").write_text(t, encoding="utf-8")
    head = "\n".join(texts[:2]) or "\n".join(texts[:8])
    alltext = "\n".join(texts)
    cjk = sum(1 for c in head if "\u4e00" <= c <= "\u9fff")
    lang = "zh" if cjk > len(head) * 0.08 else "en"
    rtype = next((k for k, p in TYPE_PATTERNS if re.search(p, head)), "unknown")
    std = next((k for k, p in STD_PATTERNS if re.search(p, alltext)), "unknown")
    unit_hits = {}
    for scale, p in UNIT_PATTERNS:
        unit_hits[scale] = len(re.findall(p, alltext))
    cands = {}
    for st, p in STATEMENTS.items():
        scored = []
        for i, t in enumerate(texts, 1):
            hits = len(re.findall(p, t))
            if not hits:
                continue
            nums = len(re.findall(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", t))
            scored.append((hits * 5 + min(nums, 80) / 4, i))
        cands[st] = [p for _, p in sorted(scored, reverse=True)[:6]]
    info = {"file": str(pdf), "sha256": sha256(pdf), "pages": len(texts), "language": lang, "report_type": rtype,
            "standard": std, "unit_hits": unit_hits, "statement_candidates": cands,
            "title_lines": [l.strip() for l in head.split("\n") if l.strip()][:12]}
    (out / "probe.json").write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
    return info


def rows(pdf, page_no: int, y_tol=2.5) -> list[dict]:
    """Reconstruct statement rows: label text + numeric tokens (left→right)."""
    doc = _open(pdf)
    page = doc[page_no - 1]
    words = page.get_text("words")  # x0, y0, x1, y1, word, block, line, wno
    words.sort(key=lambda w: (round(w[1] / y_tol), w[0]))
    lines, cur, cur_y = [], [], None
    for w in sorted(words, key=lambda w: (w[1], w[0])):
        yc = (w[1] + w[3]) / 2
        if cur_y is None or abs(yc - cur_y) <= y_tol:
            cur.append(w)
            cur_y = yc if cur_y is None else (cur_y + yc) / 2
        else:
            lines.append(cur)
            cur, cur_y = [w], yc
    if cur:
        lines.append(cur)
    out = []
    for ln in lines:
        ln.sort(key=lambda w: w[0])
        label = [w[4] for w in ln if not NUM.match(w[4])]
        nums = [(w[4], round(w[0], 1)) for w in ln if NUM.match(w[4]) and re.search(r"\d", w[4])]
        out.append({"label": "".join(label) if any("\u4e00" <= c <= "\u9fff" for c in "".join(label)) else " ".join(label),
                    "numbers": [n for n, _ in nums], "x": [x for _, x in nums], "y": round(ln[0][1], 1)})
    return out


def _match(label: str, idx: dict) -> str | None:
    lab = re.sub(r"^[一二三四五六七八九十]+、|^[（(][一二三四五六七八九十\d]+[)）]|^(加|减|其中)[:：]|[（(]?(损失|亏损|净亏损)以[“\"]?[-－]?[”\"]?号填列[)）]?|\s+", "", label)
    lab = re.sub(r"[（(]?(附注)?[五六七八九十\d一二三四]+[\d.]*[)）]?$", "", lab).strip().lower()
    if not lab:
        return None
    if lab in idx:
        return idx[lab]
    for k, v in idx.items():
        if len(k) >= 4 and (lab == k or (lab.startswith(k) and len(lab) - len(k) <= 3)):
            return v
    return None


def draft(pdf, pages: list[int], periods: list[str], scale="1", lang="zh") -> dict:
    """Draft facts from statement pages. ``periods`` maps numeric columns left→right."""
    idx = taxonomy.synonyms_index()
    facts, unmatched = {}, []
    sc = Decimal(scale)
    for p in pages:
        for r in rows(pdf, p):
            if not r["numbers"] or not r["label"]:
                continue
            key = _match(r["label"], idx)
            nums = r["numbers"][-len(periods):] if len(r["numbers"]) >= len(periods) else r["numbers"]
            if key is None:
                unmatched.append({"page": p, "label": r["label"], "numbers": r["numbers"]})
                continue
            for per, tok in zip(periods, nums):
                v = parse_number(tok)
                if v is None or per in facts.get(key, {}):
                    continue
                facts.setdefault(key, {})[per] = {"v": str(v * sc), "page": p, "printed": tok, "label": r["label"],
                                                  "basis": "DISCLOSED", "review": "DRAFT"}
    return {"facts": facts, "unmatched_rows": unmatched}
