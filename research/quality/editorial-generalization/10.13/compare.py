"""Collect native browser evidence from unmodified library pages and offline reports."""
import json
from pathlib import Path
from playwright.sync_api import sync_playwright

here = Path(__file__).resolve().parent
method = here / 'method'
method.mkdir(exist_ok=True)
results = {}
with sync_playwright() as playwright:
    browser = playwright.chromium.launch()
    page = browser.new_page(viewport={'width': 1440, 'height': 980}, device_scale_factor=0.65)
    for version, source, codes in [('library', Path('public'), ['002415', '600206', '600900']),
                                   ('10.12', here.parent / '10.12', ['601816', '603697']),
                                   ('10.13', here, ['601816', '603697'])]:
        for code in codes:
            path = source / (code + '.html' if version == 'library' else code + '/report.html')
            page.goto(path.resolve().as_uri())
            page.evaluate('document.fonts.ready')
            key = version + '-' + code
            results[key] = dict(title=page.title(), figures=page.locator('figure').count(),
                                visible=page.locator('figure:visible').count(),
                                chain_open=page.locator('details#chain[open]').count(),
                                headings=page.locator('h2').all_inner_texts())
            page.screenshot(path=method / (key + '.png'))
    browser.close()
(method / 'comparison.json').write_text(json.dumps(results, indent=2, ensure_ascii=False) + '\n')
