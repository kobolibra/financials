#!/usr/bin/env python3
"""Prepare a standalone research dossier from one complete, text-searchable A-share PDF."""
from argparse import ArgumentParser, Namespace
from pathlib import Path
import json
import os
import re

import analysis_workbook as workbook
import editorial_discovery as discovery
import fin_intake as intake
import v2_builder as builder

# Shanghai 60/68, Shenzhen 00/30, Beijing 4x/8x/92x. Annual and interim reports print the code in a
# table cell without a colon ("股票代码000651股票上市证券交易所…" once squashed), quarterlies with one.
A_SHARE = r'(?:[03468]\d{5}|92\d{4})'
IDENTITY = re.compile(r'(?:A股股票代码|A股代码|公司代码|证券代码|股票代码)[:：]?\s*(' + A_SHARE + r')(?!\d)')
FALLBACK_CODE = re.compile(r'\b(' + A_SHARE + r')\.(?:SH|SZ|BJ)\b', re.IGNORECASE)
COMPANY = re.compile(
    r'[\u3400-\u9fff]{2,40}(?:[（(][\u3400-\u9fff]{1,20}[）)][\u3400-\u9fff]{0,20})?'
    r'(?:股份有限公司|集团有限公司)'
)


def dual_listing_codes(page):
    # Squashing a whole page concatenates the six- and four-digit cells.
    rows = [intake.squash(line) for line in page.splitlines() if line.strip()]
    return {rows[i+1] for i, label in enumerate(rows[:-3])
            if label == '股票代码' and ['A股','H股'] in
            [rows[j:j+2] for j in range(max(0,i-8),i-1)]
            and re.fullmatch(A_SHARE, rows[i+1])
            and re.fullmatch(r'\d{4,5}', rows[i+2])
            and rows[i+3] == '股票上市证券交易所'}


def listing_codes(pages):
    """Never append a section number to a five-digit H share code."""
    codes = set()
    for page in pages:
        lines = [intake.squash(line) for line in page.splitlines() if line.strip()]
        for i, line in enumerate(lines):
            if re.match(r'^H股[:：]', line):
                continue
            codes.update(IDENTITY.findall(line))
            if i+1 < len(lines) and re.search(r'(?:公司|股票|证券|A股)代码[:：]?$', line):
                cell = re.fullmatch('(' + A_SHARE + r')(?:[（(]A股[）)](?:[、,，].*)?)?', lines[i+1])
                if cell:
                    codes.add(cell[1])
    return codes


PROFILE_WINDOW = 40


def profile_pages(doc):
    """Company-profile pages (公司简介 / 公司信息 / 公司基本情况 with a mainland exchange) in the front matter."""
    out = []
    for i in range(min(PROFILE_WINDOW, len(doc))):
        page = doc[i].get_text()
        flat = intake.squash(page)
        if (re.search(r'公司简介|公司信息|公司基本情况', flat)
                and re.search(r'上海证券交易所|深圳证券交易所|北京证券交易所', flat)):
            out.append(page)
    return out


def profile_codes(pages):
    """Only the issuer's stock profile, with a mainland exchange and adjacent A-share cells."""
    codes = set()
    exchanges = {'上海证券交易所': 'SH', '上交所': 'SH', '深圳证券交易所': 'SZ', '深交所': 'SZ',
                 '北京证券交易所': 'BJ', '北交所': 'BJ'}
    for page in pages:
        rows = [intake.squash(line) for line in page.splitlines() if line.strip()]
        for i, row in enumerate(rows[:-3]):
            header = rows[max(0, i-6):i]
            if row != 'A股' or not any(re.fullmatch(r'(?:(?:[一二三四五六七八九十百0-9X]+)[、.．])?公司股票简况', h) for h in header) or '股票代码' not in header:
                continue
            exchange = exchanges.get(rows[i+1])
            m = re.fullmatch('(' + A_SHARE + r')(?:\.(SH|SZ|BJ))?', rows[i+3])
            if m and exchange and m[2] in (None, exchange) and exchange == (
                    'SH' if m[1][0]=='6' else 'SZ' if m[1][0] in '03' else 'BJ'):
                codes.add(m[1])
    return codes


def legal_names(pages):
    """Use only a labelled company identity field, not a glossary or list of subsidiaries."""
    field = re.compile(r'^(?:[0-9.、]+)?(?:公司(?:的)?)?(?:法定)?中文(?:名称|全称)[:：]?(.*)$')
    names = set()
    for page in pages:
        lines = [intake.squash(x) for x in page.splitlines() if x.strip()]
        for i, line in enumerate(lines):
            match = field.fullmatch(line)
            if not match:
                continue
            value = match[1] or (lines[i+1] if i+1 < len(lines) else '')
            value = re.split(r'[（(](?:以下)?简称', value)[0]
            if COMPANY.fullmatch(value):
                names.add(value)
    return names


def identity(pdf, supplied_code=None, supplied_name=None):
    with intake.pymupdf().open(pdf) as doc:
        text = [page.get_text() for page in list(doc)[:12]]
        # An explicit issuer code on the cover outranks affiliates listed in the glossary.
        if not supplied_code and len(listing_codes(text[:2])) > 1:
            raise SystemExit('ISSUER_CONFLICTING_COVER_CODES')
        codes = listing_codes(text[:1])
        if not codes:
            codes = listing_codes(text)
        if not codes:
            codes = {code for page in text for code in dual_listing_codes(page)}
        if not codes:
            codes = set(FALLBACK_CODE.findall(' '.join(text)))
        if not codes:
            # A long A+H(+GDR) annual report can open with image-only covers and a long chairman's
            # letter; its 公司简介 page ("A 股代码：601601") then sits beyond the first 12 pages.
            codes = listing_codes(profile_pages(doc))
        if not supplied_code and len(codes) != 1:
            profile = profile_codes(page.get_text() for page in doc)
            if len(profile) == 1 and (not codes or profile <= codes):
                codes = profile
        if not supplied_code and len(codes) != 1:
            raise SystemExit('ISSUER_IDENTITY_REQUIRES_CODE: inspect the original cover and pass --code')
        code = supplied_code or next(iter(codes))
        ident = intake.detect_identity(doc, code)
        cover_lines = [intake.squash(line) for line in text[0].splitlines()]
        names = [line for line in cover_lines if COMPANY.fullmatch(line)]
        if not names:
            names = [name for line in cover_lines for name in COMPANY.findall(line)]
        if not names and len(text)>1:
            names = [line for line in map(intake.squash,text[1].splitlines())
                     if COMPANY.fullmatch(line)]
            if not names:
                names = [m[1] for m in re.finditer('('+COMPANY.pattern+r')(?=20[0-9]{2}年)', intake.squash(text[1]))]
        if not supplied_name and not names:
            labels = legal_names(text)
            if not labels:
                labels = legal_names(doc[i].get_text() for i in range(len(text),len(doc)))
            if len(labels) == 1:
                names = list(labels)
        if not supplied_name and not names:
            raise SystemExit('ISSUER_IDENTITY_REQUIRES_FULL_LEGAL_NAME: inspect the original cover and pass --name')
        if not supplied_name and len(set(names)) != 1:
            raise SystemExit('ISSUER_CONFLICTING_LEGAL_NAMES')
        if not supplied_code and any('公司股票简况' in intake.squash(p) for p in (doc[i].get_text() for i in range(min(len(doc),PROFILE_WINDOW)))):
            from delivery_audit import filing_cover
            if not filing_cover(doc, code, supplied_name or names[0], ident['fiscal_period']):
                raise SystemExit('ISSUER_PROFILE_CONFLICT')
        return code, supplied_name or names[0], ident['fiscal_period']


def main(argv=None, *, require_source_coverage=True):
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('pdf', type=Path)
    parser.add_argument('--code')
    parser.add_argument('--name')
    parser.add_argument('--short')
    parser.add_argument('--url')
    parser.add_argument('--work-root', default='work/dossiers')
    parser.add_argument('--formal', action='store_true', help='Also compile a V2 candidate for strict review')
    parser.add_argument('--deliver', action='store_true', help='Build and verify an offline article in an empty work root')
    parser.add_argument('--author-plan',type=Path,help='Apply a source-bound AI research plan before V2 review')
    parser.add_argument('--discover-source',action='store_true',help='Index physical PDF pages before any automatic adapter')
    parser.add_argument('--source-map',type=Path,help='Replay author-selected physical tables; no supplied amounts')
    parser.add_argument('--discover-author',action='store_true',help='Prepare the evidence and decision sheets without rendering a candidate')
    args = parser.parse_args(argv)
    if args.discover_source or args.discover_author:
        from delivery import clean_root
        from source_review import discover
        if args.deliver or args.formal or args.author_plan or (args.discover_source and (args.discover_author or args.source_map)):
            parser.error("Choose independent source review or author discovery")
        clean_root(args.work_root,args)
        root=intake.ROOT/args.work_root
        args.deliver=args.formal=True
        os.environ['FINANCIALS_DOSSIER_ROOT']=args.work_root
        return discover(args.pdf,root,None if args.discover_source else lambda:prepare(args,require_source_coverage))
    if args.author_plan and not args.formal:
        parser.error('--author-plan requires --deliver --formal')
    if args.source_map and not args.formal:
        parser.error('--source-map requires discovery or formal delivery')
    if args.formal and not args.deliver:
        parser.error('--formal requires --deliver')
    if args.deliver:
        from delivery import clean_root, guarded
        clean_root(args.work_root, args)
        os.environ['FINANCIALS_DOSSIER_ROOT'] = args.work_root
        # every delivery leaves a receipt: delivered (0), blocked by a gate (2) crashed (3), or pending formal review (4)
        status = guarded(args.work_root, lambda: prepare(args, require_source_coverage), formal=args.formal)
        if status:
            raise SystemExit(status)
        return None
    os.environ['FINANCIALS_DOSSIER_ROOT'] = args.work_root
    return prepare(args, require_source_coverage)


def prepare(args, require_source_coverage):
    if args.deliver:
        from image_evidence import check_scan
        check_scan(args.pdf, intake.ROOT / args.work_root)
    code, name, period = identity(args.pdf, args.code, args.name)
    dossier = Namespace(code=code, period=period, name=name, short=args.short or name,
                        pdf=args.pdf, url=args.url, candidate=True, route=None, force=False,
                        write=True, allow_residual=False, out=None, source_probe=False,
                        editorial_selection_version=2, require_source_coverage=require_source_coverage)
    if (intake.folder(code, period) / 'research-brief.json').exists():
        raise SystemExit('AUTHORED_DOSSIER_EXISTS: use an empty --work-root')
    intake.cmd_init(dossier)
    base = intake.folder(code, period)
    ledger = json.loads((base / 'source-ledger.json').read_text())
    # The pinned pre-coverage fixtures replay their original authored briefs.
    ledger['issuer']['analysis_workbook_version'] = workbook.VERSION if require_source_coverage else 1
    if not require_source_coverage:
        ledger['issuer'].pop('fact_schema', None)  # frozen pre-contract replays stay legacy ledgers
    (base / 'source-ledger.json').write_text(json.dumps(ledger, ensure_ascii=False, indent=2) + '\n')
    if getattr(args,'source_map',None):
        from source_review import read_map
        with intake.pymupdf().open(args.pdf) as doc:
            mapping=json.loads(args.source_map.read_text())
            ledger['source_review']=read_map(doc,mapping,ledger['issuer'])
        (base/'source-ledger.json').write_text(json.dumps(ledger,ensure_ascii=False,indent=2)+'\n')
    extracted = False
    try:
        intake.cmd_auto(dossier)
        extracted = True
    finally:
        ledger = json.loads((base / 'source-ledger.json').read_text())
        pages = {int(p.stem[1:]): re.sub(r'\s+', '', p.read_text(encoding='utf-8'))
                 for p in sorted((base / 'extracted').glob('p*.txt'))}
        signals = builder.rc.text_sector_signals(pages)
        business = builder.rc.business_text_signals(pages)
        if (signals != ledger['issuer'].get('sector_text_signals', {})
                or business != ledger['issuer'].get('business_text_signals', {})):
            if signals != ledger['issuer'].get('sector_text_signals', {}):
                ledger['issuer']['sector_text_signals'] = signals
            if business:
                ledger['issuer']['business_text_signals'] = business
            else:
                ledger['issuer'].pop('business_text_signals', None)
            (base / 'source-ledger.json').write_text(json.dumps(ledger, ensure_ascii=False, indent=2) + '\n')
        # Bind regulated scope before the single capability snapshot consumed by
        # discovery, workbook and delivery. A later enrichment leaves a stale block.
        if extracted and args.deliver and args.formal and ledger['issuer'].get('statement_format') == 'securities':
            from financial_scope import securities_scope
            with intake.pymupdf().open(intake.ROOT/ledger['source']['source_path']) as doc:
                ledger['financial_scope']=securities_scope(ledger, doc)
            (base / 'source-ledger.json').write_text(json.dumps(ledger, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        if extracted and ledger.get('source_review'):
            from source_review import check_map
            check_map(ledger['source_review'],ledger)
            (base/'source-ledger.json').write_text(json.dumps(ledger,ensure_ascii=False,indent=2)+'\n')
        plan = builder.rc.assess(ledger)
        opportunities = discovery.build_index(base, plan, ledger['source']['physical_pages_observed'])
        (base / discovery.INDEX_FILE).write_text(
            json.dumps(opportunities, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        print('READING_LEADS', base / discovery.INDEX_FILE)
    (base / 'capabilities.json').write_text(json.dumps(plan, ensure_ascii=False, indent=2) + '\n')
    print('RESEARCH_DOSSIER', base, 'ROUTE', plan['publication_route'])
    if args.deliver:
        from delivery import deliver
        deliver(base, ledger, opportunities, formal=args.formal,
                author_plan=getattr(args,'author_plan',None), discover=getattr(args,'discover_author',False))
        return base
    book = workbook.write(base, ledger, opportunities)
    print('ANALYSIS_WORKBOOK', base / 'analysis-workbook.md', 'leads', len(book.get('tensions') or []),
          'high', len(workbook.material_ids(book)))
    if not (base / 'v2-draft.json').is_file() and plan['publication_route'] in builder.rc.AUTHORING_ROUTES.values():
        builder.cmd_scaffold(dossier)
    next_steps(base, code, period, args.work_root, plan)


def next_steps(base, code, period, root, plan):
    """Write the exact follow-up commands for this dossier (the env var is easy to forget)."""
    env = f'FINANCIALS_DOSSIER_ROOT={root}'
    ready = plan['publication_route'] in builder.rc.AUTHORING_ROUTES.values()
    lines = [f'# {code} {period} · 下一步', '',
             f'路由：`{plan["publication_route"]}`' + ('' if ready else f'，阻断：{", ".join(plan["blockers"])}'), '',
             '1. 有可比输入时先读 `research-exhibits.html` 的变动归因、量率竞争解释与跨表检验；再读 `analysis-workbook.md`（按重大性排序的研究张力）与 `editorial-opportunities.json` 指向的原页。',
             '2. 复核未映射行：', f'   `{env} python skills/ashare-financial-storytelling/tools/fin_intake.py coverage --code {code} --period {period}`',
             '3. 把 `research-brief.draft.json` 改写为 `research-brief.json`：删除全部 TODO，逐条处理 `workbook_review` 中的 HIGH 线索，并在 `question_review` 逐题填写图证 A、论点 B 或有原页边界的 C（见 Playbook 10）。',
             f'   `{env} python skills/ashare-financial-storytelling/tools/research_evidence.py --code {code} --period {period}`',
             '4. 在 `v2-draft.json` 选图（`new_figures`/`order`/`roles`），按 Playbook 10 的交付蓝图写正文。',
             f'   `{env} python skills/ashare-financial-storytelling/tools/v2_builder.py apply --code {code} --period {period}`',
             f'   `{env} python skills/ashare-financial-storytelling/tools/fin_intake.py preflight --code {code} --period {period} --require-research-evidence`',
             f'   `python research/shared/source_publication.py {base} {base}/report.html`',
             '5. 浏览器四视口图证、逐图自评、对标两份同库报告，然后：',
             f'   `python research/shared/autonomous_editorial_audit.py --dossier {base} --html {base}/report.html --strict`', '']
    (base / 'NEXT_STEPS.md').write_text('\n'.join(lines), encoding='utf-8')
    print('NEXT_STEPS', base / 'NEXT_STEPS.md')


if __name__ == '__main__':
    main()
