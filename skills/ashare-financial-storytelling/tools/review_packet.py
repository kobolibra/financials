"""Private, offline review index. No reviewer decisions or network requests."""
from hashlib import sha256
from html import escape
import json
import os

from autonomous_editorial_audit import (review_binding, author_template, _peer_candidates,
                                         _distinct_peers, figure_shots)


def prepare(root, folder):
    from delivery import write
    ledger=json.loads((folder/'source-ledger.json').read_text())
    issuer=ledger['issuer']
    source=ledger['source']
    original=(root/source['source_path']).resolve()
    if not original.is_relative_to(root.resolve()) or sha256(original.read_bytes()).hexdigest()!=source['original_bytes_sha256']:
        raise ValueError('PACKET_SOURCE_DRIFT')
    os.link(original,folder/'original.pdf')
    binding=review_binding(folder,folder/'report.html')
    # Keep the unmodified byte binding for approval. A second, diagnostic
    # digest isolates the single host-relative locator for replay comparisons.
    relative=dict(ledger,source=dict(source,source_path='original.pdf'))
    write(folder/'replay.json',dict(ledger_sha256=sha256(json.dumps(relative,sort_keys=True,
          ensure_ascii=False).encode()).hexdigest(),original_sha256=binding['source'],
          artifacts={k:v for k,v in binding['files'].items() if k!='source-ledger.json'}))
    catalog=json.loads((root/'site/research_catalog.json').read_text())
    record=dict(period=issuer['fiscal_period'],sector_adapter=issuer['statement_format'] if issuer.get('statement_format') in ('bank','futures','securities') else 'industrial')
    peers=_distinct_peers(_peer_candidates(root,issuer,record,catalog,limit=None),2)
    report=dict(review_binding=binding,html_sha256=binding['files']['report.html'],
                original_pdf_sha256=binding['source'],suggested_peers=peers)
    form=author_template(folder,report,binding['figures'])
    write(folder/'editorial-self-review.json',form)
    links=['replay.json','original.pdf','report.html','source-ledger.json','research-brief.json','publication.json',
           'editorial-manifest.json','editorial-self-review.json','initial-strict.json',
           'visual-qa/chromium/browser.json','visual-qa/webkit/browser.json']
    def link(name):
        return f'<a href="{escape(name)}">{escape(name)}</a>'
    page=['<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width">',
          '<title>内部审阅</title><style>body{margin:4vw auto;width:92%;max-width:1100px;font:17px/1.7 system-ui;overflow-wrap:anywhere}a{color:#066368;margin-right:1em}img{width:100%}section{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,360px),1fr));gap:16px}</style>',
          '<h1>'+escape(issuer['name']+' '+issuer['fiscal_period'])+' · 待审</h1>',
          '<p>私有草稿。作者须逐图核对七项意见和 R1–R5、V1–V6，填写两份当前参照。财经和视觉由两位不同真人独立签发，统筹另核身份与回执摘要。任何缺项均不得发布。</p>',
          '<p>原件 SHA256 '+binding['source']+'<br>正文 SHA256 '+report['html_sha256']+'</p>',
          ' '.join(map(link,links)), '<h2>参照候选</h2>']
    for peer in peers:
        raw=(root/'public'/peer['href'].lstrip('/')).read_bytes()
        if sha256(raw).hexdigest()!=peer['html_sha256']:
            raise ValueError('PACKET_PEER_DRIFT')
        name='peer-'+peer['code']+'.html'
        (folder/name).write_bytes(raw)
        page.append(link(name)+escape(peer['period'])+' · '+peer['html_sha256']+'<br>')
    page.append('<p>在仓库根目录执行以下命令，D 为内层目录。填写 editorial-self-review.json 后复跑。独立回执由统筹单独保管。</p><code>python research/shared/autonomous_editorial_audit.py --dossier "$D" --html "$D/report.html" --strict</code>')
    for fid in binding['figures']:
        page.append('<h2>'+escape(fid)+'</h2><section>')
        for png in figure_shots(fid):
            svg=png[:-3]+'svg'
            if any(k not in binding['files'] for k in (svg,png)):
                raise ValueError('PACKET_FIGURE_MISSING '+fid)
            page.append('<div>'+link(png)+link(svg)+f'<a href="{escape(png)}"><img loading="lazy" src="{escape(png)}" alt="{escape(fid)}"></a></div>')
        page.append('</section>')
    (folder/'review.html').write_text('\n'.join(page)+'</html>')
