"""Real local catalog navigation; run from repo root, screenshots kept outside public."""
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from pathlib import Path
from playwright.sync_api import sync_playwright, TimeoutError as NavigationTimeout
import sys, json

PUBLIC = Path(__file__).resolve().parents[1] / 'public'


class Local(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(PUBLIC), **kwargs)

    def log_message(self, *args):
        pass


def exercise(browser, url, width, output, delay, action):
    page = browser.new_page(viewport=dict(width=width, height=844), color_scheme='dark' if width==375 else 'light')
    page.set_default_timeout(4500)
    page.route('**/*', lambda r: r.continue_() if r.request.url.startswith(url) else r.abort())
    page.route(url+'prior', lambda r: r.fulfill(content_type='text/html',body='<a href="/">Library</a>'))
    errors=[]
    page.on('pageerror',lambda e: errors.append(str(e)))
    page.on('console', lambda e: print(e.text,flush=True) if e.text.startswith('HIST') else None)
    page.add_init_script("""if(top===self){
      for (const method of ['pushState','replaceState']) {
        const orig=history[method];
        history[method]=function(...args){const r=orig.apply(this,args);console.log('HIST',method,JSON.stringify(history.state),location.search);return r}
      }
      addEventListener('popstate',()=>console.log('HIST pop',JSON.stringify(history.state),location.href));
    }""")
    def snap(tag):
        state = page.evaluate("""() => [location.pathname, location.search,history.state,
          !!document.querySelector('#edition[open]'),document.querySelector('object')?.contentDocument?.location.hash,
          document.querySelector('.query')?.value,document.querySelectorAll('article:not([hidden])').length]""")
        print(width,delay,action,tag,state,flush=True)
        if action in ('back','escape'):
            page.screenshot(path=output/f'{width}-{delay}-{tag}.png')
        return state
    try:
        page.goto(url+'prior')
        page.click('a')
        page.wait_for_selector('.query')
        page.fill('.query','000-invalid')
        page.fill('.query','002410')
        if delay:
            page.wait_for_timeout(delay)
        page.click('article:visible h3')
        page.wait_for_function("""() => document.querySelector('#edition object')?.contentDocument?.body?.dataset.readingEdition==='v3'""")
        page.wait_for_timeout(210)
        snap('open')
        if action=='popup':
            with page.expect_popup() as result:
                page.click('#edition a')
            pop=result.value
            pop.wait_for_function("document.body.dataset.originalSpacing==='checked'")
            assert pop.url.endswith('002410.html')
            pop.close()
        if action in ('back','close','history','escape'):
            # Real hit testing is required to move focus into the nested document.
            point=page.evaluate("""() => {
                const obj=document.querySelector('#edition object'), d=obj.contentDocument;
                const link=d.querySelector('a[href="#effects"]');
                link.scrollIntoView({block:'center',behavior:'instant'});
                const b=obj.getBoundingClientRect(), r=link.getBoundingClientRect();
                return [b.x+obj.clientLeft+r.x+r.width/2,b.y+obj.clientTop+r.y+r.height/2];
            }""")
            page.mouse.click(*point)
            focus=page.evaluate("document.activeElement.tagName")
            print('focus',focus,flush=True)
            assert focus=='OBJECT',focus
            assert page.evaluate("history.state?.chapter")=='effects'
            page.wait_for_timeout(800)
            assert page.evaluate("""() => {let doc=document.querySelector('object').contentDocument;let r=doc.querySelector('#effects').getBoundingClientRect();return r.top<doc.defaultView.innerHeight && r.bottom>0}""")
            snap('chapter')
        def back():
            if action=='history':
                page.evaluate('history.back()')
            else:
                try:
                    page.go_back(wait_until='commit',timeout=850)
                except NavigationTimeout:
                    pass  # Subframe-only traversals do not emit a top-level commit.
            page.wait_for_timeout(300)
        if action in ('back','history'):
            back()
            assert snap('first')[3]
            page.wait_for_function("document.querySelector('object').contentDocument.scrollingElement.scrollTop<5", timeout=1300)
        if action in ('close','popup'):
            page.click('#edition button')
            page.wait_for_timeout(250)
        elif action=='escape':
            page.keyboard.press('Escape')
            page.wait_for_timeout(250)
        else:
            back()
        state=snap('catalog')
        assert state[0]=='/' and 'q=002410' in state[1] and not state[3] and state[-2:]==['002410',1]
        assert not errors,errors
        page.fill('.query','600926')
        assert page.locator('article:visible').count()==1
        back()
        assert page.url==url+'prior',page.url
    finally:
        page.close()


def main(output, actions):
    output.mkdir(parents=True,exist_ok=False)
    failures=[]
    with ThreadingHTTPServer(('127.0.0.1',0),Local) as server,sync_playwright() as p:
        Thread(target=server.serve_forever,daemon=True).start()
        for engine,width in [('webkit',375),('chromium',1440)]:
            browser=getattr(p,engine).launch()
            for delay in [350,0]:
                for action in actions:
                    try:
                        exercise(browser,f'http://127.0.0.1:{server.server_port}/',width,output,delay,action)
                    except Exception as e:
                        failures.append((width,delay,action,str(e)[:220],e.__traceback__.tb_next.tb_lineno))
                        print('FAIL',failures[-1],flush=True)
            browser.close()
        server.shutdown()
    (output/'failures.json').write_text(json.dumps(failures))
    assert not failures,failures


if __name__=='__main__':
    main(Path(sys.argv[1]),sys.argv[2:] or ['back','close','direct','history','popup','escape'])
