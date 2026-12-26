"""Capture the chosen native SVG, never a scroll offset or a neighboring mobile figure."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'research/shared'))
from profit_chain_audit import check_svg

TARGETS = [('601628.html','profit-chain-overview'), ('research/2026-h1-v10/688111.html','fig-04'),
           ('600036-2026q1.html','parent-profit-change'), ('300394-2026q3.html','profit-chain-overview')]


def capture(browser, url, output, width, theme, path, fid):
    page = browser.new_page(viewport=dict(width=width,height=900),color_scheme=theme)
    page.set_default_timeout(15000)
    digest = hashlib.sha256((ROOT/'public'/path).read_bytes()).hexdigest()
    for version in ('before','after'):
        if version=='before':
            response = page.goto(url+'/'+path)
            frame = page
        else:
            assert page.goto(url+'/').body() == (ROOT/'public/index.html').read_bytes()
            with page.expect_response(lambda r:r.status==200 and r.url in (url+'/'+path,url+'/'+path[:-5])) as event:
                page.locator(f'article a[href="/{path}"] h3').click()
            response = event.value
            page.wait_for_function("document.querySelector('#edition object')?.contentDocument?.body?.dataset.readingEdition==='v3'")
            frame = page.frames[-1]
        assert hashlib.sha256(response.body()).hexdigest() == digest
        frame.evaluate("document.querySelectorAll('details').forEach(d=>d.open=true)")
        figure = frame.locator('#'+fid)
        svg = figure.locator('svg:visible')
        assert svg.count()==1, (path,fid,width,svg.count())
        data = svg.evaluate('''s=>({id:s.closest("figure").id, markup:new XMLSerializer().serializeToString(s),
            labels:[...s.querySelectorAll("text")].map(t=>t.textContent), width:s.getBoundingClientRect().width})''')
        assert data['id']==fid and data['width']>0
        stem = f'{path.split("/")[-1][:-5]}-{fid}-{width}-{theme}-{version}'
        if version=='after':
            with page.expect_download() as download:
                figure.locator('button:visible').first.click()
            export = download.value.path().read_text()
            (output/(stem+'.svg')).write_text(export)
            if path=='601628.html':
                assert sum('法定营业总收入' in t for t in data['labels'])==1
                assert svg.locator('[data-chain-node="revenue"]').get_attribute('fill')=='#426972'
                assert svg.locator('text').nth(3).get_attribute('fill')=='#426972'
                check_svg(export,'601628',svg.get_attribute('data-original-pdf-sha256'))
                assert len(re.findall(r'>[^<>]*法定营业总收入</text>',export))==1
            if fid=='fig-04':
                assert not re.search(r'[\d.]\s*万', ''.join(data['labels']))
                assert not re.search(r'[\d.]\s*万', ''.join(re.findall(r'<text[^>]*>(.*?)</text>',export)))
            page.go_back()
            page.wait_for_selector('#edition', state='hidden')
        canvas = browser.new_page(viewport=dict(width=width,height=900),color_scheme=theme)
        background = '#142327' if theme=='dark' and version=='after' else 'white'
        canvas.set_content(f'<style>body{{margin:0;background:{background}}}svg{{display:block;width:{data["width"]}px;height:auto}}</style>'+data['markup'])
        canvas.locator('svg').screenshot(path=output/(stem+'.png'))
        canvas.close()
        print(json.dumps(dict(path=path,sha256=digest,id=fid,width=width,theme=theme,version=version,
                              file=stem+'.png',first=data['labels'][:2]),ensure_ascii=False),flush=True)
    page.close()


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('url')
    parser.add_argument('out',type=Path)
    args=parser.parse_args()
    args.out.mkdir(parents=True,exist_ok=True)
    with sync_playwright() as pw:
        for engine,widths in [(pw.chromium,[390,768,1440]),(pw.webkit,[375])]:
            browser=engine.launch()
            for width in widths:
                for theme in ('light','dark'):
                    for path,fid in TARGETS:
                        capture(browser,args.url.rstrip('/'),args.out,width,theme,path,fid)
            browser.close()
