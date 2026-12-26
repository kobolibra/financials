"""Exercise every chart, signed axis and period link at four reading widths."""
import argparse
import json
import os
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def run(url, output):
    output.mkdir(exist_ok=True, parents=True)
    errors = []
    with sync_playwright() as pw:
        for engine, widths in [(pw.chromium, [1440,768,390]), (pw.webkit, [375])]:
            b = engine.launch(executable_path=os.getenv(engine.name.upper() + '_PATH'))
            for width in widths:
                page = b.new_page(viewport=dict(width=width, height=970), locale='zh-CN')
                page.on('pageerror', lambda e: errors.append(str(e)))
                response = page.goto(url)
                if url.startswith('http'):
                    assert response.status == 200 and response.body() == (ROOT/'public/index.html').read_bytes()
                page.evaluate('document.fonts.ready')
                page.screenshot(path=output / f'index-{width}.png')
                # Capture the new reader surfaces, not just the unchanged first paint.
                path=page.locator('template[data-lens="cash-chain"]').first.get_attribute('data-report')
                page.select_option('#choose',path)
                page.locator('#tabs button',has_text='利润与现金').click()
                for mode in ('drivers','chain'):
                    page.locator(f'#views [data-lens="{mode}"]').click()
                    page.locator('#interpretation').screenshot(path=output/f'{mode}-{width}.png')
                    if url.startswith('http'):
                        page.wait_for_function("mode=>new URLSearchParams(location.search).get('lens')===mode",arg=mode)
                        page.reload()
                        assert page.locator(f'#views [data-lens="{mode}"]').get_attribute('aria-pressed')=='true'
                        assert page.locator('#interpretation .rrow').count()>0
                page.locator('#views [data-lens="level"]').click()
                data = json.loads(page.locator('#source').text_content())
                assert page.locator('article:visible').count() == len(data)
                page.fill('.query', '天孚 2026Q3')
                assert page.locator('article:visible a').get_attribute('href') == '/300394-2026q3.html'
                page.click('#reset')
                page.click('[data-filter="银行"]')
                page.select_option('#period','2026Q1')
                assert page.locator('article:visible').count() == 1
                page.click('article:visible button')
                assert page.locator('#read').get_attribute('href') == '/600036-2026q1.html'
                if url.startswith('http'):
                    # Exercise the real host's canonical redirect even on Python's static server.
                    report = page.locator('#read').get_attribute('href')
                    clean = report.removesuffix('.html')
                    if url.startswith(('http://127.0.0.1:', 'http://localhost:')):
                        # Simulate the final pathname before the object's load event.
                        body = (ROOT/'public'/report.lstrip('/')).read_text()
                        body += f"<script>history.replaceState(null, '', {json.dumps(clean)})</script>"
                        page.route('**' + report, lambda r: r.fulfill(body=body, content_type='text/html; charset=utf-8'))
                    page.click('article:visible h3')
                    page.wait_for_function('''() => document.querySelector('#edition object')
                        ?.contentDocument?.body?.dataset.readingEdition === 'v3' ''')
                    if url.startswith(('http://127.0.0.1:', 'http://localhost:')):
                        assert page.locator('#edition object').evaluate('o=>o.contentDocument.location.pathname') == clean
                    assert page.locator('#edition a').get_attribute('href') == report
                    page.go_back()
                    page.wait_for_selector('#edition', state='hidden')
                    assert page.locator('article:visible').count() == 1
                page.fill('.query','不存在的代码')
                assert page.locator('#empty-state').is_visible()
                page.click('#clear')
                assert page.locator('article:visible').count() == len(data)
                summary = page.evaluate("""() => {
                  const choose=document.querySelector('#choose'), faults=[];
                  const data=JSON.parse(document.querySelector('#source').textContent);
                  let charts=0;
                  for (const [path, r] of Object.entries(data)) {
                    choose.value=path;
                    choose.dispatchEvent(new Event('change'));
                    const btns=document.querySelectorAll('#tabs button');
                    for (const [i, t] of r.tests.entries()) {
                      charts++;
                      if(btns.length)btns[i].click();
                      document.querySelector('#proof').open=true;
                      if (document.documentElement.scrollWidth>innerWidth+1 ||
                          document.querySelector('#read').getAttribute('href')!==path ||
                          document.querySelector('#question').textContent!==t.question ||
                          document.querySelectorAll('.formula').length < (t.prior?3:1))
                        faults.push([path,t.id,'reading']);
                      const lens=document.querySelector('#views [data-lens="drivers"]');
                      if(Boolean(lens)!==Boolean(t.prior))faults.push([path,t.id,'evidence-gate']);
                      if(lens){
                        lens.click();
                        const plot=document.querySelector('#interpretation');
                        if(plot.hidden||!plot.querySelector('.rproof .rrow')||!plot.textContent.includes('下一份披露')||
                           document.documentElement.scrollWidth>innerWidth+1)faults.push([path,t.id,'driver-view']);
                        const chain=document.querySelector('#views [data-lens="chain"]');
                        if(chain){chain.click();if(!plot.textContent.includes('末行不再加一次'))faults.push([path,t.id,'chain']);}
                        document.querySelector('#views [data-lens="level"]').click();
                      }
                      const nums=[...(t.prior?.yuan||[]),...t.current.yuan].map(Number);
                      const min=Math.min(0,...nums), span=Math.max(0,...nums)-min||1;
                      for (const key of t.prior?['current','prior']:['current']) {
                        const rects=document.querySelectorAll('.stacks .'+key+' i');
                        if(rects.length!==3)faults.push([path,t.id,'count']);
                        rects.forEach((el,j)=>{
                          const rail=el.parentNode.getBoundingClientRect(), bar=el.getBoundingClientRect();
                          const n=Number(t[key].yuan[j]);
                          if (rail.width<50 || Math.abs(bar.width-rail.width*Math.abs(n)/span)>.2 ||
                             Math.abs(bar.left-rail.left-rail.width*(Math.min(n,0)-min)/span)>.2)
                            faults.push([path,t.id,'axis',j]);
                        });
                      }
                    }
                  }
                  return {charts,faults}
                }""")
                assert not summary['faults'] and not errors, (width,summary,errors)
                print(engine.name, width, len(data), summary, flush=True)
                page.close()
            b.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--url', default=(ROOT/'public/index.html').as_uri())
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    run(args.url, args.out)
