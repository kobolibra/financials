"""Compare raw historical reports, reader and original popups at equal widths."""
from pathlib import Path
from playwright.sync_api import sync_playwright

js="""()=>{let a=[];document.querySelectorAll('details').forEach(d=>d.open=true); for(let s of document.querySelectorAll('svg')){
let ts=[...s.querySelectorAll('text')].filter(t=>t.getBoundingClientRect().width);
for(let [i,t] of ts.entries()){let b=t.getBoundingClientRect();
for(let o of ts.slice(i+1)){let c=o.getBoundingClientRect();if(Math.min(b.right,c.right)-Math.max(b.left,c.left)>1&&Math.min(b.bottom,c.bottom)-Math.max(b.top,c.top)>1)a.push([t.textContent,o.textContent,Math.round(b.x-c.x),Math.round(b.y-c.y),s.closest('section')?.id])}
}}return a}"""

from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from functools import partial
from threading import Thread
import sys
out=Path('work/old-link-qa')
out.mkdir(parents=True,exist_ok=True)
if len(sys.argv)>1:url=sys.argv[1]
else:
 server=ThreadingHTTPServer(('127.0.0.1',0),partial(SimpleHTTPRequestHandler,directory='public'))
 Thread(target=server.serve_forever,daemon=True).start()
 url='http://127.0.0.1:%s'%server.server_port
html=[]
with sync_playwright() as pw:
 for w,engine in [(375,pw.webkit),(390,pw.chromium)]:
  b=engine.launch();p=b.new_page(viewport=dict(width=w,height=850));p.set_default_timeout(9000)
  for code in ['300394-2026q3','300394-2026q1','600690','300548','300570']:
   path='/'+code+'.html';html.append(f'<h2>{code} {w}</h2>')
   def shot(frame,name):
    a=frame.evaluate(js)
    src=f'{code}-{w}-{name}.png'
    frame.locator('svg[data-chain-layout]:visible').first.screenshot(path=out/src)
    html.append(f'<img width="{w}" src="{src}">')
    print(code,w,name,a,flush=True)
    if name!='raw': assert not a,(code,w,name,a)
   p.goto(url+path);shot(p,'raw')
   p.goto(url+'/');p.locator(f'article a[href="{path}"] h3').click()
   p.wait_for_function("document.querySelector('object').contentDocument?.body?.dataset.readingEdition==='v3'")
   shot(p.frames[-1],'reader')
   with p.expect_popup() as pop:p.locator('#edition a').click()
   q=pop.value
   q.wait_for_url(lambda current: current in (url+path,url+path.removesuffix('.html')),wait_until='load')
   q.wait_for_function("document.body?.dataset.originalSpacing==='checked'",timeout=6000)
   shot(q,'original')
   q.close()
  b.close()
(out/'compare.html').write_text('<meta charset=utf-8>原始字节 / 阅读版 / 目录原版'+''.join(html))
