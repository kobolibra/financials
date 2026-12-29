from pathlib import Path
from html.parser import HTMLParser
import unittest,json,subprocess,sys,tempfile
HERE=Path(__file__).resolve().parent
ROOT=HERE.parent/'public'
sys.path.insert(0,str(HERE))
from portal_builder import build, compile_row
class Parser(HTMLParser):
 def __init__(self): super().__init__();self.links=[];self.company=[];self.filters=[];self.ids=[]
 def handle_starttag(self,t,a):
  d=dict(a)
  if t=='a':self.links.append(d.get('href',''));self.company.extend([d.get('href')] if 'company' in d.get('class','').split() else [])
  if t=='button' and 'filter' in d.get('class','').split():self.filters.append(d.get('data-filter'))
  if 'id' in d:self.ids.append(d['id'])
class Tests(unittest.TestCase):
 def setUp(self):
  self.s=(ROOT/'index.html').read_text();self.data=json.loads((HERE/'research_catalog.json').read_text());self.p=Parser();self.p.feed(self.s)
 def test_catalogue_unique_company_routes(self):
  self.assertGreaterEqual(len(self.data['issuers']),7)
  self.assertEqual(len(self.data['issuers']),self.data['published_issuer_count'])
  self.assertEqual(len(self.p.company),len(self.data['issuers']))
  self.assertEqual(set(self.p.company),set(x['href'] for x in self.data['issuers']))
 def test_original_three_not_suppressed(self):
  self.assertEqual(set(self.p.company)&{'/300394.html','/300308.html','/300502.html'}, {'/300394.html','/300308.html','/300502.html'})
 def test_new_four_in_same_list(self):
  for k in ['600036','688111','600519','000333']:self.assertTrue(any(k in path for path in self.p.company))
 def test_comparative_is_topic_not_company(self):
  self.assertIn('/optical-2026h1.html',self.p.links)
  self.assertNotIn('/optical-2026h1.html',self.p.company)
 def test_old_four_not_featured(self):
  self.assertNotIn('./research/2026-h1-v10/index.html',self.p.links)
  self.assertNotIn('/research/2026-h1-v10/index.html',self.p.company)
 def test_one_primary_catalogue(self):
  self.assertIn('companies',self.p.ids)
  self.assertEqual(set(self.p.filters),{'all',*(x['industry'] for x in self.data['issuers'])})
  self.assertEqual(len(set(self.p.ids)),len(self.p.ids))
 def test_input_is_not_hardcoded_to_builder_source(self):
  for v in self.data['issuers']:
   self.assertTrue(v['name'] in self.s and v['code'] in self.s)
 def test_no_external_assets_or_iframe(self):
  self.assertNotIn('<iframe',self.s.lower())
  self.assertNotIn('<script src=',self.s.lower())
 def test_synthetic_next_issuer_in_same_home(self):
  with tempfile.TemporaryDirectory() as tmp:
   sample=dict(self.data['issuers'][0])
   sample.update(code='999999',name='验收模拟公司',exchange='SH',industry='新能源',
                 sub='行业拓展回归测试',href='/research/999999.html',
                 story='模拟公司仅用于目录泛化测试',deck='不属于实际财务研究',
                 period='20269M',rank=len(self.data['issuers'])+1,signal='NOT_CHECKED',signal_label='来源门槛',spark=None)
   catalog=dict(self.data)
   catalog['issuers']=[*self.data['issuers'],sample]
   catalog['published_issuer_count']=len(catalog['issuers'])
   # A synthetic router test has no actual PDF. Inject the reader data at the compiler boundary.
   page=build(catalog,lambda row: [] if row['code']=='999999' else compile_row(row))
   parsed=Parser();parsed.feed(page)
   self.assertEqual(len(parsed.company),len(self.data['issuers'])+1)
   self.assertIn('/research/999999.html',parsed.company)
   self.assertIn('新能源',parsed.filters)
   self.assertIn('全部 '+str(len(self.data['issuers'])+1),page)
   self.assertIn('显示 '+str(len(self.data['issuers'])+1)+' / '+str(len(self.data['issuers'])+1)+' 家公司',page)
   self.assertIn('2026Q3',page)
   self.assertIn('/optical-2026h1.html',parsed.links)
   for route in self.p.company:self.assertIn(route,parsed.company)
 def test_catalog_reports_reconcile_including_all_periods(self):
  from decimal import Decimal as D
  raw=self.s.split('id="source">')[1].split('</script>')[0]
  data=json.loads(raw)
  self.assertEqual(set(data),{r['href'] for r in self.data['issuers']+self.data['period_reports']})
  for href,report in data.items():
   self.assertTrue(report['tests'],href)
   for t in report['tests']:
    for key in ['current','prior']:
     if key not in t:continue
     a,b,c=map(D,t[key]['yuan'])
     self.assertEqual(a+t['sign']*b,c)
     self.assertTrue(all(v>0 for v in t[key]['pages']))
    if 'prior' in t:
     self.assertEqual(sum(map(D,t['effects'])),D(t['change']))
     self.assertEqual(D(t['current']['yuan'][2])-D(t['prior']['yuan'][2]),D(t['change']))
    else:self.assertNotIn('effects',t)
    if 'segments' in t:
     self.assertEqual(sum(D(s['gross']) for s in t['segments']),D(t['current']['yuan'][2]))
     if t['segments'][0]['change'] is not None:
      self.assertEqual(sum(D(s['change']) for s in t['segments']),D(t['change']))
  self.assertEqual(data['/601628.html']['tests'][0]['current']['yuan'][2],'42083000000')
  self.assertEqual(data['/600036-2026q1.html']['tests'][0]['effects'][0],
                   str(D(data['/600036-2026q1.html']['tests'][0]['current']['yuan'][0])
                       -D(data['/600036-2026q1.html']['tests'][0]['prior']['yuan'][0])))
  self.assertEqual(data['/300308.html']['tests'][0]['current']['yuan'][2],'12933751931.11')
 def test_reject_wrong_parent_duplicate_and_unsupported_period(self):
  from copy import deepcopy
  for change in [dict(parent_href='/wrong'),dict(period='2026Q3'),dict(period='2026H1')]:
   cat=deepcopy(self.data)
   cat['period_reports'][0].update(change)
   with self.assertRaises(ValueError):build(cat,lambda row: [])
 def test_released_route_cannot_be_dropped_or_moved(self):
  from copy import deepcopy
  from portal_builder import published_routes
  released=published_routes()
  self.assertEqual(len(released),len(self.data['issuers'])+len(self.data.get('period_reports',[])))
  dropped=deepcopy(self.data);dropped['issuers']=dropped['issuers'][1:];dropped['published_issuer_count']-=1
  moved=deepcopy(self.data);moved['issuers'][0]['href']='/research/moved.html'
  for cat in (dropped,moved):
   with self.assertRaises(ValueError):build(cat,lambda row: [])
 def test_catalog_required(self):
  from portal_builder import published_routes
  with tempfile.TemporaryDirectory() as tmp:
   path=Path(tmp)/'catalog.json'
   with self.assertRaises(ValueError):published_routes(path)
   path.write_text('{"issuers":[],"published_issuer_count":0}')
   with self.assertRaises(ValueError):published_routes(path)
  with self.assertRaises(ValueError):build(self.data,released=set())
  self.assertEqual(len([x for x in self.p.links if x and x.endswith('/index.html')]),3)
 def test_clean_generator_matches_html(self):
  with tempfile.TemporaryDirectory() as tmp:
   subprocess.run([sys.executable,str(HERE/'portal_builder.py'),'--out',tmp],check=True,capture_output=True)
   for file in ('index.html','catalog.json'):
    self.assertEqual((Path(tmp)/file).read_bytes(),(ROOT/file).read_bytes())


class DirectoryOrder(unittest.TestCase):
 def test_series_are_grouped_and_signals_require_a_basis(self):
  from portal_builder import entry
  data=json.loads((HERE/'research_catalog.json').read_text())
  html=build(data)
  self.assertLess(html.index('<section id="companies"'),html.index('<section id="reader"'))
  self.assertNotIn('回到图解',html)
  self.assertEqual(html.count('class="series"'),len(data['issuers']))
  for issuer in data['issuers']:
   group=html.split('data-issuer="'+issuer['code']+'"',1)[1].split('</article></div>',1)[0]
   for r in [issuer]+[t for t in data['period_reports'] if t['code']==issuer['code']]:
    self.assertIn('href="'+r['href']+'"',group)
  sample=dict(data['issuers'][0],topics=[],period='2026H1',signal_label='2026H1')
  self.assertNotIn('class="signal"',entry(sample,False))


if __name__=='__main__':unittest.main()
