"""Exercise the actual catalog -> reader -> standalone report path."""
from urllib.parse import urljoin


def open_catalog_report(page, href, errors):
    home = page.url
    expected = urljoin(home, href)
    routes = {expected, expected.removesuffix('.html')}
    page.locator(f'#company-cards article a[href="{href}"]').click()
    page.locator('#edition[open]').wait_for(state='visible')
    page.wait_for_function("""() => document.querySelector('#edition object')
        ?.contentDocument?.body?.dataset.readingEdition === 'v3'""")
    embedded = page.locator('#edition object')
    assert page.url == home and embedded.get_attribute('data') == href, (home, href)
    assert embedded.evaluate('o => o.contentDocument.URL') in routes, href
    assert embedded.evaluate("o => !!o.contentDocument.querySelector('svg')"), href
    original = page.locator('#edition a')
    assert original.get_attribute('href') == href, href
    with page.expect_popup() as popup:
        original.click()
    report = popup.value
    report.on('pageerror', lambda exc: errors.append(str(exc)))
    report.wait_for_url(lambda url: url in routes, wait_until='load')
    if report.viewport_size != page.viewport_size:
        report.set_viewport_size(page.viewport_size)
    report.wait_for_function("() => document.body.dataset.originalSpacing === 'checked'")
    page.locator('#edition button').click()
    page.locator('#edition object').wait_for(state='detached')
    return report


if __name__ == '__main__':
    import json
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
    from functools import partial
    from pathlib import Path
    from threading import Thread
    from playwright.sync_api import sync_playwright

    catalog = json.loads(Path('site/research_catalog.json').read_text())
    with ThreadingHTTPServer(('127.0.0.1', 0), partial(SimpleHTTPRequestHandler, directory='public')) as server, sync_playwright() as pw:
        Thread(target=server.serve_forever, daemon=True).start()
        home = f'http://127.0.0.1:{server.server_port}/'
        browser = pw.chromium.launch()
        for width in (1440, 390):
            for item in catalog['issuers'] + catalog.get('period_reports', []):
                errors = []
                context = browser.new_context(viewport={'width': width, 'height': 900})
                page = context.new_page()
                page.on('pageerror', lambda exc: errors.append(str(exc)))
                page.goto(home)
                report = open_catalog_report(page, item['href'], errors)
                report.locator('a[href="/#companies"]').first.click()
                report.wait_for_url(home + '#companies')
                assert not errors, (item['href'], errors)
                context.close()
        browser.close()
        server.shutdown()
