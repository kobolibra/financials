"""Quality gates: static (content contract) + browser (layout) + PDF export.

Static gates enforce the content contract of references/11-quality-gates.md;
browser gates open the real HTML in Chromium at 1440 / 1024 / 768 / 390 px and
measure what a reader sees: no page-level horizontal scroll, no overlapping or
clipped chart labels, no chart text rendered below 10 px.  Screenshots of every
figure are written for the mandatory human-eye self-review.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

HAND_NUM = re.compile(r"(?<![\w{.:@])[-−+]?\d[\d,]*(?:\.\d+)?\s*(?:%|％|亿|万|元|pp|个百分点|倍|天|bn\b|m\b|x\b|bps|美元|港元)")
ALLOWED = re.compile(r"(19|20)\d\d(年|H1|H2|Q[1-4]|FY|9M)?|第\d+页|p\.\d+|Q[1-4]|\d+月\d+日|\d+(项|条|个|家|张|季|期|年)")
TAKEAWAY_MAX = {"zh": 120, "en": 260}
VIEWPORTS = [(1440, 900), (1024, 800), (768, 1000), (390, 844)]


def _strings(obj, path=""):
    if isinstance(obj, str):
        yield path, obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if k in ("params", "exhibit", "id", "schema", "language", "lead", "decision", "page", "nav"):
                continue
            yield from _strings(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _strings(v, f"{path}[{i}]")


def static(analysis: dict, manifest: dict, workbook: list | None, doc_type: str) -> list[dict]:
    res = []

    def gate(gid, ok, detail="", level="FAIL"):
        res.append({"gate": gid, "status": "PASS" if ok else level, "detail": detail})

    lang = analysis.get("language", "zh")
    todos = [p for p, s in _strings(analysis) if "TODO" in s]
    gate("no_todo", not todos, todos[:10])
    gate("macros_resolved", not manifest.get("unresolved_macros"), manifest.get("unresolved_macros", [])[:10])
    hand = []
    for p, s in _strings(analysis):
        clean = re.sub(r"\{\{[^}]+\}\}", "", s)
        clean = ALLOWED.sub("", clean)
        for m in HAND_NUM.finditer(clean):
            hand.append(f"{p}: {m.group(0)}")
    gate("numbers_from_macros", not hand, hand[:15])
    th = analysis.get("thesis") or {}
    miss = [k for k in ("claim", "mechanism", "alternative", "falsifier") if not th.get(k)]
    gate("thesis_complete", not miss, miss)
    kp = analysis.get("key_points") or []
    gate("key_points_3_6", 3 <= len(kp) <= 6, len(kp))
    figs = [b for s in analysis.get("sections", []) for b in s.get("blocks", []) if b.get("type") == "exhibit"]
    bad_t = [b["exhibit"] for b in figs if not str(b.get("title", "")).rstrip().endswith(("？", "?"))]
    gate("figure_titles_are_questions", not bad_t, bad_t)
    long_t = [b["exhibit"] for b in figs if len(re.sub(r"\{\{[^}]+\}\}", "0000", b.get("takeaway", ""))) > TAKEAWAY_MAX.get(lang, 120)]
    gate("takeaway_length", not long_t, long_t)
    no_rc = [b["exhibit"] for b in figs if not b.get("read") or not b.get("counter")]
    gate("every_figure_has_read_and_counter", not no_rc, no_rc)
    gate("first_exhibit_is_profit_flow", bool(figs) and figs[0]["exhibit"].startswith("profit_flow"),
         figs[0]["exhibit"] if figs else None)
    ok_figs = [e for e in manifest.get("exhibits", []) if e["status"] == "OK"]
    need = 8 if doc_type in ("annual", "interim", "prospectus") else 5
    gate("figure_count", len(ok_figs) >= need, f"{len(ok_figs)} rendered (min {need})")
    unavailable = [e["exhibit"] + ": " + e["reason"] for e in manifest.get("exhibits", []) if e["status"] != "OK"]
    gate("no_unavailable_exhibits_in_spec", not unavailable, unavailable, level="WARN")
    gate("sections_3plus", len(analysis.get("sections", [])) >= 3, len(analysis.get("sections", [])))
    gate("watchlist_3plus", len(analysis.get("watchlist", [])) >= 3, len(analysis.get("watchlist", [])))
    gate("limitations_listed", len(analysis.get("limitations", [])) >= 1)
    if doc_type in ("annual", "interim"):
        gate("notes_review_4plus", len(analysis.get("notes_review", [])) >= 4, len(analysis.get("notes_review", [])))
    gate("red_flags_commented", not manifest.get("uncommented_flags"), manifest.get("uncommented_flags"))
    gate("tie_out_checks", not manifest.get("checks", {}).get("blocking"), manifest.get("checks"))
    if workbook is not None:
        high = [l["id"] for l in workbook if l["severity"] == "HIGH"]
        rev = {r.get("lead"): r for r in analysis.get("workbook_review", [])}
        undisposed = [h for h in high if h not in rev or rev[h].get("decision") not in ("thesis", "support", "defer", "immaterial")]
        weak = [h for h in high if h in rev and rev[h].get("decision") in ("support", "defer", "immaterial")
                and len(rev[h].get("reason", "")) < 8]
        gate("workbook_high_leads_disposed", not undisposed and not weak, {"undisposed": undisposed, "no_reason": weak})
    return res


JS_AUDIT = r"""
() => {
  const out = {overflow: document.documentElement.scrollWidth - window.innerWidth, overlaps: [], clipped: [], small: [], unresolved: document.querySelectorAll('.unresolved').length};
  const vis = el => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && el.offsetParent !== null; };
  document.querySelectorAll('figure svg.chart').forEach((svg) => {
    if (!vis(svg.parentElement)) return;
    const fig = svg.closest('figure'); const fid = fig ? fig.id : '?';
    const sr = svg.getBoundingClientRect();
    const vb = svg.viewBox.baseVal; const scale = sr.width / (vb && vb.width ? vb.width : sr.width);
    const texts = [...svg.querySelectorAll('text')].filter(t => t.textContent.trim().length);
    // glyph ink box: CJK fonts report ascent+descent ≈1.45em; ink spans ≈ baseline−0.88em … baseline+0.12em
    const boxes = texts.map(t => { const r = t.getBoundingClientRect(); const h = r.height; return {t: t.textContent.trim(), x0: r.left, y0: r.top + 0.19*h, x1: r.right, y1: r.bottom - 0.12*h, fs: parseFloat(t.getAttribute('font-size')||'12')*scale}; });
    boxes.forEach(b => {
      if (b.x0 < sr.left - 1 || b.x1 > sr.right + 1 || b.y0 < sr.top - 1 || b.y1 > sr.bottom + 1) out.clipped.push(fid + ': ' + b.t);
      if (b.fs < 10) out.small.push(fid + ': ' + b.t + ' ' + b.fs.toFixed(1) + 'px');
    });
    for (let i = 0; i < boxes.length; i++) for (let j = i + 1; j < boxes.length; j++) {
      const a = boxes[i], b = boxes[j];
      const ix = Math.min(a.x1, b.x1) - Math.max(a.x0, b.x0) - 1, iy = Math.min(a.y1, b.y1) - Math.max(a.y0, b.y0) - 1;
      if (ix > 0 && iy > 0) out.overlaps.push(fid + ': "' + a.t + '" × "' + b.t + '"');
    }
  });
  return out;
}
"""


def browser(html_path, outdir, pdf=True) -> dict:
    from playwright.sync_api import sync_playwright
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    res = {"viewports": {}, "screens": []}
    url = Path(html_path).resolve().as_uri()
    with sync_playwright() as p:
        b = p.chromium.launch()
        for w, h in VIEWPORTS:
            pg = b.new_page(viewport={"width": w, "height": h}, device_scale_factor=1)
            pg.goto(url)
            pg.wait_for_timeout(400)
            a = pg.evaluate(JS_AUDIT)
            a["status"] = "PASS" if a["overflow"] <= 1 and not a["overlaps"] and not a["clipped"] and not a["small"] and not a["unresolved"] else "FAIL"
            res["viewports"][str(w)] = a
            shot = out / f"page_{w}.png"
            pg.screenshot(path=str(shot), full_page=True)
            res["screens"].append(shot.name)
            if w in (1440, 390):
                for i, fig in enumerate(pg.query_selector_all("figure.fig")):
                    fp = out / f"fig{i + 1:02d}_{w}.png"
                    fig.screenshot(path=str(fp))
            pg.close()
        if pdf:
            pg = b.new_page()
            pg.goto(url)
            pg.emulate_media(media="print")
            pdf_path = Path(html_path).with_suffix(".pdf")
            pg.pdf(path=str(pdf_path), format="A4", print_background=True, prefer_css_page_size=True)
            res["pdf"] = str(pdf_path)
            pg.close()
        b.close()
    res["status"] = "PASS" if all(v["status"] == "PASS" for v in res["viewports"].values()) else "FAIL"
    return res


def review_gate(review_path, html_path) -> dict:
    p = Path(review_path)
    if not p.exists():
        return {"gate": "self_review", "status": "FAIL", "detail": "review.json missing (fill templates/review.template.json after viewing screenshots)"}
    r = json.loads(p.read_text(encoding="utf-8"))
    sha = hashlib.sha256(Path(html_path).read_bytes()).hexdigest()
    scores = r.get("scores", {})
    keys = ["R1", "R2", "R3", "R4", "R5", "V1", "V2", "V3", "V4", "V5", "V6"]
    vals = [scores.get(k, {}).get("score") for k in keys]
    probs = []
    if r.get("html_sha256") != sha:
        probs.append("review bound to a different HTML (re-review current bytes)")
    if any(v is None for v in vals):
        probs.append("missing scores")
    else:
        if min(vals) < 2:
            probs.append("an item scored < 2")
        if sum(vals) / len(vals) < 2.5:
            probs.append("average < 2.5")
    if r.get("p0"):
        probs.append("open P0: " + "; ".join(r["p0"]))
    return {"gate": "self_review", "status": "PASS" if not probs else "FAIL", "detail": probs, "html_sha256": sha}


def run(analysis_path, html_path, manifest_path, outdir, workbook_path=None, doc_type="interim",
        do_browser=True, review_path=None):
    an = json.loads(Path(analysis_path).read_text(encoding="utf-8"))
    man = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    wb = json.loads(Path(workbook_path).read_text(encoding="utf-8")) if workbook_path and Path(workbook_path).exists() else None
    result = {"static": static(an, man, wb, doc_type)}
    if do_browser:
        result["browser"] = browser(html_path, outdir)
    if review_path:
        result["review"] = review_gate(review_path, html_path)
    fails = [g["gate"] for g in result["static"] if g["status"] == "FAIL"]
    if do_browser and result["browser"]["status"] != "PASS":
        fails.append("browser")
    if review_path and result["review"]["status"] != "PASS":
        fails.append("self_review")
    result["status"] = "PASS" if not fails else "FAIL"
    result["failing"] = fails
    Path(outdir, "qa.json").write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return result
