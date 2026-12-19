"""Evidence preparation for PDF-only delivery. No issuer table or editorial inputs."""

from copy import deepcopy
from decimal import Decimal as D
import re

import fin_intake as fi

LABELS = {
    'rev': '营业收入',
    'pretax': '利润总额',
    'parent_net': '归属于上市公司股东的净利润',
    'adjusted_parent': '归属于上市公司股东的扣除非经常性损益的净利润',
    'cfo': '经营活动产生的现金流量净额',
}
MONEY = r'-?\d{1,3}(?:,\d{3})*\.\d{2}'


def summary(doc, ledger):
    """Only the labelled, eight-column 9M layout. Never infer a base from a rate."""
    if not ledger['issuer']['fiscal_period'].endswith('9M'):
        return {}
    for number in range(min(5, len(doc))):
        page = doc[number]
        text = re.sub(r'\s+', '', page.get_text())
        head = text.partition('营业收入')[0]
        if not all(s in head for s in ('本报告期', '年初至报告期末', '上年同期', '主要会计数据')):
            continue
        if not re.search('单位[：:]元', head) or not re.search('调整前调整后.*调整前调整后', head):
            continue
        # Resolve the right-hand group by both caption and current/prior
        # statement amounts. Keep the left-hand group independently.
        out = {}
        for k, label in LABELS.items():
            body = text.partition(label)[2]
            if not body:
                continue
            body = re.split('归属于|利润总额|经营活动|基本每股|本报告期末', body)[0]
            words = [w for w in page.get_text('words') if re.fullmatch(MONEY, w[4])]
            hits = []
            for row in fi.rows_on_page(page):
                cells = [n for n in row['numbers'] if re.fullmatch(MONEY, n['printed'])]
                if len(cells) != (4 if k == 'cfo' else 8):
                    continue
                if ''.join(n['printed'] for n in cells) not in body:
                    continue
                if any(not any(n['printed'] == w[4] for w in words) for n in cells):
                    continue
                hits.append(cells)
            if len(hits) != 1:
                continue
            cells = hits[0]
            triple = cells[-4:-1]
            vals = [D(n['printed'].replace(',', '')) for n in triple]
            f = ledger['facts']
            if k == 'adjusted_parent' and 'parent_net' in out:
                from notes_extract import _fact

                for side, cell in (('', triple[0]), ('_prior', triple[2])):
                    key = k + side
                    if key not in f:
                        f[key] = _fact(
                            cell,
                            D(1),
                            '扣非归母净利润',
                            number + 1,
                            f['parent_net' + side]['period'],
                            bool(side),
                            label,
                        )
            if k not in f or k + '_prior' not in f:
                continue
            if [D(f[t]['yuan']) for t in (k, k + '_prior')] != [vals[0], vals[2]]:
                raise ValueError('RESTATED_STATEMENT_COLUMN_MISMATCH ' + k)
            out[k] = dict(
                page=number + 1,
                label=label,
                cumulative=triple,
                quarter=cells[:3] if len(cells) == 8 else [],
            )
        if out:
            return out
    return {}


def bind(ledger, doc):
    if not ledger['issuer'].get('restatement_review_required'):
        return
    data = summary(doc, ledger)
    if not data:
        return
    ledger['adjustment_table'] = data
    f = ledger['facts']
    for key, row in data.items():
        cur, before, after = row['cumulative']
        different = before['printed'] != after['printed']
        rule = dict(
            status='restated' if different else 'unchanged',
            evidence_pages=[row['page']],
            reason=row['label'] + '按摘要累计本期和调整后列与报表交叉核对。',
            method='SUMMARY_9M',
            source_cells=row['cumulative'],
            source_sha256=ledger['source']['original_bytes_sha256'],
        )
        if different:
            old = f[key + '_prior']
            archive = deepcopy(old)
            archive.update(
                yuan=before['printed'].replace(',', ''),
                page=row['page'],
                source_row_label=row['label'],
                source_column='上年同期累计调整前',
                source_cells=[before],
                extraction='SUMMARY_ARCHIVE',
                disclosure_version='original_before_restatement',
            )
            old['disclosure_version'] = 'restated'
            rule['original_fact'] = key + '_original'
            f[rule['original_fact']] = archive
        ledger.setdefault('comparison_basis', {})[key] = rule


def triage(items, threshold=None):
    """Prioritize only. Neither an unmapped amount nor a matching subtotal clears a row."""
    results = []
    for item in items:
        label = item['printed_label']
        where = item['statement']
        amounts = []
        for field in ('printed_current', 'printed_comparative'):
            raw = str(item.get(field) or '').replace(',', '').strip('()（）')
            if re.fullmatch(r'[-+]?\d+(?:\.\d+)?', raw):
                amounts.append(abs(D(raw)))
        size = max(amounts, default=None)
        peripheral = bool(re.search('综合收益|每股收益|重新计量|转入留存收益|折算差额', label))
        sensitive = bool(re.search('营业利润|利润总额|所得税费用|净利润$|现金流量净额|购建固定资产', label))
        impact = (
            'RECHECK_ENDPOINT'
            if sensitive
            else (
                'OUTSIDE_MECHANISM'
                if peripheral
                else 'CHECK_COMPONENT' if where in ('is', 'cf') else 'CHECK_EXPOSURE'
            )
        )
        priority = 1 if sensitive else 3 if peripheral else 2
        if threshold and not peripheral and size is not None and size >= threshold:
            priority = 1
        results.append(
            dict(
                id=item['id'],
                label=label,
                page=item['physical_page'],
                statement=where,
                y=item['position_y'],
                preceding=item['preceding_canonical_key'],
                magnitude_printed=str(size) if size is not None else None,
                impact=impact,
                priority=priority,
                materiality='NOT_CHECKED',
            )
        )
    return sorted(
        results, key=lambda r: (r['priority'], -D(r['magnitude_printed'] or 0), r['page'], r['y'])
    )


if __name__ == '__main__':
    import argparse
    import json
    from pathlib import Path

    parser = argparse.ArgumentParser()
    parser.add_argument('queue', type=Path)
    parser.add_argument('out', type=Path)
    args = parser.parse_args()
    rows = []
    for report in json.loads(args.queue.read_text())['rows']:
        ranked = triage(report['items'])
        sizes = sorted([D(r['magnitude_printed']) for r in ranked if r['magnitude_printed']])
        # Relative to this filing only. No cross-unit amount ranking.
        rows.append(
            dict(
                sha256=report['source_pdf_sha256'],
                items=triage(report['items'], sizes[int(len(sizes) * 0.8)] if sizes else None),
            )
        )
    args.out.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + '\n')
