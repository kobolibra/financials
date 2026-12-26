#!/usr/bin/env python3
"""Run a frozen blind holdout: one official PDF per empty folder, no issuer hints.

The manifest lists only the official URL and the expected SHA-256 of each original::

    {"samples": [{"id": "s1", "url": "https://...PDF", "sha256": "<64 hex>"}]}

For each sample the script downloads the PDF into ``<out>/<id>/filing.pdf``, refuses a SHA
mismatch, runs ``start_report.py --deliver --formal`` without ``--code/--name/--short`` and writes
``<out>/<id>/receipt.json`` (exit code, blockers, sector route, produced files).  Originals and
run outputs stay under ``work/`` (git-ignored) and are removed after the receipt unless ``--keep``.
Nothing here judges correctness; the independent recomputation is a separate step.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'work'
START = ROOT / 'skills/ashare-financial-storytelling/tools/start_report.py'
SHA = re.compile(r'[0-9a-f]{64}')
ID = re.compile(r'[A-Za-z0-9_-]{1,40}')


def load_manifest(path):
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    samples = data.get('samples') if isinstance(data, dict) else None
    if not isinstance(samples, list) or not samples:
        raise SystemExit('MANIFEST_SAMPLES_REQUIRED')
    seen = set()
    for s in samples:
        if set(s) != {'id', 'url', 'sha256'}:
            raise SystemExit('MANIFEST_ONLY_ID_URL_SHA256_ALLOWED ' + json.dumps(sorted(s)))
        if not ID.fullmatch(str(s['id'])) or s['id'] in seen:
            raise SystemExit('MANIFEST_ID_INVALID_OR_DUPLICATE ' + str(s['id']))
        if not str(s['url']).startswith('https://') or not SHA.fullmatch(str(s['sha256'])):
            raise SystemExit('MANIFEST_URL_OR_SHA_INVALID ' + str(s['id']))
        seen.add(s['id'])
    return samples


def inside_work(path):
    path = path.resolve()
    if WORK.resolve() not in path.parents:
        raise SystemExit('OUTPUT_MUST_BE_UNDER_WORK ' + str(path))
    return path


def free_mb(path):
    return shutil.disk_usage(path).free // (1024 * 1024)


def download(url, target, timeout):
    with urlopen(Request(url, headers={'User-Agent': 'Mozilla/5.0'}), timeout=timeout) as response:
        data = response.read()
    target.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def run_sample(sample, out, *, python, min_free_mb, keep, timeout, fetch=download, runner=subprocess.run):
    folder = out / sample['id']
    receipt = {'schema': 'financials.blind_holdout_receipt.v1', 'id': sample['id'], 'url': sample['url'],
               'expected_sha256': sample['sha256'], 'started': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
               'arguments': ['--deliver', '--formal', '--url'], 'issuer_hints_passed': False}
    if folder.exists() and any(folder.iterdir()):
        receipt.update(status='NOT_RUN', reason='SAMPLE_FOLDER_NOT_EMPTY')
        return receipt
    folder.mkdir(parents=True, exist_ok=True)
    if free_mb(folder) < min_free_mb:
        receipt.update(status='NOT_RUN', reason=f'DISK_BELOW_{min_free_mb}MB', free_mb=free_mb(folder))
        return receipt
    pdf, run = folder / 'filing.pdf', folder / 'run'
    try:
        actual = fetch(sample['url'], pdf, timeout)
    except Exception as error:  # network failure is recorded, never retried silently
        receipt.update(status='NOT_RUN', reason='DOWNLOAD_FAILED ' + type(error).__name__)
        return receipt
    receipt['actual_sha256'] = actual
    if actual != sample['sha256']:
        receipt.update(status='NOT_RUN', reason='SHA256_MISMATCH')
        pdf.unlink(missing_ok=True)
        return receipt
    receipt['pdf_bytes'] = pdf.stat().st_size
    command = [python, str(START), str(pdf), '--url', sample['url'], '--work-root', str(run), '--deliver', '--formal']
    began = time.monotonic()
    done = runner(command, cwd=ROOT, capture_output=True, text=True)
    receipt.update(exit_code=done.returncode, seconds=round(time.monotonic() - began, 1),
                   stdout_tail=done.stdout.splitlines()[-20:], stderr_tail=done.stderr.splitlines()[-20:])
    caps = sorted(run.glob('*/*/capabilities.json'))
    if len(caps) == 1:
        plan = json.loads(caps[0].read_text(encoding='utf-8'))
        base = caps[0].parent
        receipt.update(identified_issuer=plan.get('issuer'), fiscal_period=plan.get('fiscal_period'),
                       fiscal_period_label=plan.get('fiscal_period_label'),
                       automatic_delivery=(plan.get('automatic_delivery') or {}).get('status'),
                       sector_route=plan.get('sector_route'), publication_route=plan.get('publication_route'),
                       blockers=plan.get('blockers', []),
                       research_route=(plan.get('research_route') or {}).get('route'),
                       files=sorted(str(p.relative_to(base)) for p in base.rglob('*')
                                    if p.is_file() and 'extracted' not in p.parts and 'source' not in p.parts))
    else:
        receipt['dossiers_found'] = len(caps)
    delivery = run / 'delivery-receipt.json'
    if delivery.is_file():
        # the pipeline's own verdict: DELIVERED / BLOCKED (gate codes) / CRASHED (program error)
        outcome = json.loads(delivery.read_text(encoding='utf-8'))
        receipt['delivery'] = {k: outcome.get(k) for k in ('status', 'exit_code', 'blockers', 'stage', 'error_type', 'message', 'detail')
                               if outcome.get(k) not in (None, [], '')}
    receipt['status'] = 'RAN'  # PASS / FAIL / BLOCKED is decided by the independent recomputation
    receipt['free_mb_after'] = free_mb(folder)
    if not keep:
        pdf.unlink(missing_ok=True)
        shutil.rmtree(run, ignore_errors=True)
        receipt['originals_and_run_removed'] = True
    return receipt


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('manifest', type=Path, help='JSON with samples[{id,url,sha256}] only')
    parser.add_argument('--out', type=Path, default=WORK / 'blind')
    parser.add_argument('--min-free-mb', type=int, default=200)
    parser.add_argument('--timeout', type=int, default=60)
    parser.add_argument('--keep', action='store_true', help='keep filing.pdf and run/ after the receipt')
    parser.add_argument('--only', action='append', default=[], help='run only these sample ids')
    args = parser.parse_args(argv)
    samples = load_manifest(args.manifest)
    out = inside_work(args.out)
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for sample in samples:
        if args.only and sample['id'] not in args.only:
            continue
        receipt = run_sample(sample, out, python=sys.executable, min_free_mb=args.min_free_mb,
                             keep=args.keep, timeout=args.timeout)
        target = out / sample['id'] / 'receipt.json'
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        rows.append({k: receipt.get(k) for k in ('id', 'status', 'reason', 'exit_code', 'sector_route', 'blockers')}
                    | {'delivery': (receipt.get('delivery') or {}).get('status')})
        print(json.dumps(rows[-1], ensure_ascii=False))
    (out / 'summary.json').write_text(json.dumps(rows, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
