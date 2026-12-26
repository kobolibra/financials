"""Compare static and initialized candidate bridges, including exported source metadata."""
from pathlib import Path
import argparse
import json
import sys
from decimal import Decimal
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'research/shared'))
from editorial_geometry import check_editorial_svg
from source_publication_audit import check_vector_source


def inspect(browser, folder, name, width):
    ledger = json.loads((folder/'source-ledger.json').read_text())
    facts = ledger['facts']
    snapshots = []
    for enabled in (False, True):
        page = browser.new_page(java_script_enabled=enabled, viewport=dict(width=width, height=900))
        page.goto((folder/'report.html').resolve().as_uri())
        if enabled:
            assert page.locator('body').get_attribute('data-reading-edition') == 'v3'
        page.evaluate("document.querySelectorAll('details').forEach(d=>d.open=true)")
        svg = page.locator('#'+name+' svg:visible')
        markup = svg.evaluate('s=>new XMLSerializer().serializeToString(s)')
        check_vector_source(markup, ledger)
        check_editorial_svg(markup, issuer=ledger['issuer']['code'],
                            pdf_sha256=ledger['source']['original_bytes_sha256'])
        rows = svg.locator('rect[data-signed-yuan]').evaluate_all(
            'rs=>rs.map(r=>({x:r.getAttribute("x"),width:r.getAttribute("width"),...r.dataset}))')
        snapshots.append(rows)
        page.close()
    assert snapshots[0] == snapshots[1], (name, width, 'runtime geometry drift')
    start, end = rows[0], rows[-1]
    if name == 'nii-change':
        assert Decimal(start['width']) == Decimal(start['signedYuan']) == 0
        assert Decimal(end['signedYuan']) == Decimal(facts['nii']['yuan']) - Decimal(facts['nii_prior']['yuan'])
    else:
        for bar,key in [(start,'cash_open'),(end,'cash_close')]:
            assert Decimal(bar['beforeYuan']) == 0
            assert Decimal(bar['afterYuan']) == Decimal(facts[key]['yuan'])
            assert Decimal(bar['width']) > 0 or not Decimal(facts[key]['yuan'])
    return dict(figure=name,width=width,static_equals_runtime=True,rows=rows)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('bank', type=Path)
    parser.add_argument('industrial', type=Path)
    args = parser.parse_args()
    with sync_playwright() as pw:
        for engine,widths in [(pw.chromium,(1440,768,390)),(pw.webkit,(375,))]:
            browser = engine.launch()
            for width in widths:
                for folder,name in [(args.bank,'nii-change'),(args.industrial,'cash-close')]:
                    print(json.dumps(inspect(browser,folder,name,width)),flush=True)
            browser.close()
