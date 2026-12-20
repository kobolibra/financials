"""Post-run desktop method references only. No files enter a generation root."""

from pathlib import Path
from playwright.sync_api import sync_playwright
import sys

dest = Path(sys.argv[1])
dest.mkdir(exist_ok=True)
with sync_playwright() as pw:
    browser = pw.chromium.launch()
    for code, figure in [('002415', 'segment-gp-change'), ('600206', 'cash-formation')]:
        page = browser.new_page(viewport={'width': 1440, 'height': 1040})
        page.route('**/*', lambda r: r.continue_() if r.request.url.startswith('file:') else r.abort())
        page.goto(Path('public', code + '.html').resolve().as_uri())
        page.evaluate('document.querySelectorAll("details").forEach(d=>d.open=true)')
        page.evaluate('document.fonts.ready')
        page.locator('figure#' + figure).screenshot(path=dest / (code + '.png'))
        page.close()
    browser.close()
