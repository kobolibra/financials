"""Exhibit library (AEI-style chart families): geometry + source-value audits on the real 300394 Q3 page.

Every exhibit SVG in the published article is checked by editorial_geometry (drawn shape follows the
declared exact values) and source_publication_audit (every declared value equals the archived ledger
cell or ratio). Tampering with either the value or the shape must be caught. The YOY cross-period
mode is exercised with hostile claims.
"""
from pathlib import Path
import copy, json, re, sys, unittest
sys.path.insert(0, str(Path(__file__).resolve().parent))
from editorial_geometry import check_editorial_svg
from source_publication_audit import check_vector_source, EXHIBIT_GRAMMARS
from source_publication import check_cross_period_claims

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / 'research/issuers/300394/20269M'
PAGE = ROOT / 'public/300394-2026q3.html'


def exhibits():
    html = PAGE.read_text()
    svgs = re.findall(r'<svg\b.*?</svg>', html, flags=re.S)
    return [s for s in svgs if re.search(r'data-editorial-grammar="(' + '|'.join(EXHIBIT_GRAMMARS) + ')"', s)]


class Exhibits(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ledger = json.loads((FOLDER / 'source-ledger.json').read_text())
        cls.story = json.loads((FOLDER / 'publication.json').read_text())
        cls.sha = cls.ledger['source']['original_bytes_sha256']
        cls.svgs = exhibits()

    def audit(self, svg):
        check_editorial_svg(svg, issuer='300394', pdf_sha256=self.sha)
        return check_vector_source(svg, self.ledger)

    def grammar(self, name):
        return [s for s in self.svgs if f'data-editorial-grammar="{name}"' in s]

    def test_stock_classification_has_its_own_desktop_lane(self):
        from decimal import Decimal
        from exhibits import render_stock_delta
        from xml.etree import ElementTree
        row = dict(label='应收账款', side='asset', value=Decimal('1456923236.95'),
                   prior=Decimal('1706766736.44'), value_ref='ar', prior_ref='ar_prior')
        def draw(mobile, layout=None):
            return render_stock_delta([row], '余额变化', dates=['年初','年末'],
                                      issuer='123456', period='2025FY', pdf_sha256='a'*64,
                                      mobile=mobile, layout=layout)
        layout = 'STOCK_SEPARATE_LANES_V1'
        self.assertEqual(draw(True), draw(True, layout))
        positions = {n.text: float(n.get('y')) for n in ElementTree.fromstring(
            draw(False, layout)).iter() if n.tag.endswith('text')}
        amount = next(y for text,y in positions.items() if '-2.50' in text)
        self.assertGreaterEqual(amount - positions['资产'], 20)

    def test_every_family_is_published_in_both_editions_and_passes(self):
        families = {re.search(r'data-editorial-grammar="([A-Z0-9_]+)"', s).group(1) for s in self.svgs}
        self.assertEqual(families, set(EXHIBIT_GRAMMARS))
        for svg in self.svgs:
            with self.subTest(grammar=re.search(r'data-editorial-grammar="([A-Z0-9_]+)"', svg).group(1)):
                self.assertEqual(self.audit(svg)['original_source_vector_values'], 'PASS')
        self.assertTrue(any('data-layout="native-330"' in s for s in self.svgs))
        self.assertTrue(any('data-layout="editorial-1040"' in s for s in self.svgs))

    def test_a_retyped_value_is_caught_against_the_ledger(self):
        svg = self.grammar('SOURCE_PERIOD_COLUMNS_V1')[0]
        bad = re.sub(r'data-exact-value="([0-9]+)', lambda m: 'data-exact-value="' + str(int(m.group(1)) + 1), svg, count=1)
        with self.assertRaises(ValueError):
            self.audit(bad)

    def test_a_bar_drawn_longer_than_its_value_is_caught(self):
        svg = self.grammar('SOURCE_GROWTH_BARS_V1')[0]
        bad = re.sub(r'(data-growth-percent[^>]*?)?width="([0-9.]+)"', lambda m: m.group(0).replace(m.group(2), str(float(m.group(2)) + 9)), svg, count=0)
        with self.assertRaises(ValueError):
            self.audit(bad)

    def test_a_falsified_kpi_delta_text_is_caught(self):
        svg = self.grammar('SOURCE_KPI_BOARD_V1')[0]
        bad = svg.replace('同比 +21.3%', '同比 +31.3%', 1)
        self.assertNotEqual(bad, svg)
        with self.assertRaises(ValueError):
            self.audit(bad)

    def test_a_bar_pushed_off_the_phone_canvas_is_caught(self):
        svg = next(s for s in self.grammar('SOURCE_STOCK_DELTA_V1') if 'native-330' in s)
        # a consistent shift of the zero line: geometry still matches its declaration, but the bar leaves the canvas
        self.assertIn('data-axis-center="16"', svg)
        bad = re.sub(r'<rect x="16(\.0+)?" ', '<rect x="100" ', svg).replace('data-axis-center="16"', 'data-axis-center="100"')
        with self.assertRaisesRegex(ValueError, 'BAR_OUTSIDE_CANVAS'):
            self.audit(bad)

    def test_phone_text_that_cannot_fit_is_refused_at_render_time(self):
        # WebKit 375 clipped this exact 32-character footnote on the live Q3 page (run 43823304600)
        from exhibits import Canvas
        c = Canvas('SOURCE_KPI_BOARD_V1', 't', mobile=True, issuer='300394', period='20269M', pdf_sha256='0' * 64)
        with self.assertRaisesRegex(ValueError, 'EXHIBIT_TEXT_EXCEEDS_CANVAS'):
            c.text(16, 100, '每格小条：深色为本期，浅色为对比期（见各格标注），各格独立比例。', 10)
        c.text(16, 100, '小条：深色本期，浅色对比期；各格独立比例。', 10)

    def test_new_native_kpi_labels_and_numbers_fit_each_cell_without_truncation(self):
        from xml.etree import ElementTree as ET
        from source_publication import render_exhibit
        from exhibits import _estimated_text_px
        fg = copy.deepcopy(next(f for f in self.story['figures'] if f['family'] == 'kpi_board'))
        fg['adaptive_layout'] = 'KPI_TILE_WRAP_V2'
        fg['tiles'][0]['label'] = '本期销售商品和提供劳务收到的全部现金'
        fg['tiles'][1]['label'] = '归属于上市公司普通股股东的净利润'
        fg['tiles'][2]['label'] = 'Accounts Receivable Balance'
        for mobile in (True, False):
            with self.subTest(mobile=mobile):
                svg = render_exhibit(self.ledger, fg, mobile,
                                     {'issuer': '300394', 'pdf_sha256': self.sha},
                                     fg['question'], self.ledger['issuer']['fiscal_period'])
                self.audit(svg)  # existing independent exact-source and SVG geometry checks
                self.assertIn('data-kpi-tile-layout="KPI_TILE_WRAP_V2"', svg)
                root = ET.fromstring(svg)
                ns = {'s': 'http://www.w3.org/2000/svg'}
                tiles = [x for x in root.findall('s:rect', ns) if x.get('fill') == '#F6F7F8']
                texts = root.findall('s:text', ns)
                self.assertEqual(len(tiles), len(fg['tiles']))
                if mobile:
                    self.assertGreater(sum(t.get('data-kpi-label-line') == '2' for t in texts), 0)
                for t in texts:
                    if not any(k in t.attrib for k in ('data-kpi-label-line', 'data-exact-value', 'data-delta-label')):
                        continue
                    x, y = float(t.get('x')), float(t.get('y'))
                    matches = [rect for rect in tiles
                               if abs(float(rect.get('x')) + 14 - x) < 0.01
                               and float(rect.get('y')) < y < float(rect.get('y')) + float(rect.get('height'))]
                    self.assertEqual(len(matches), 1, ET.tostring(t, encoding='unicode'))
                    rect = matches[0]
                    width = _estimated_text_px(t.text or '', float(t.get('font-size')),
                                               int(t.get('font-weight')))
                    self.assertLessEqual(x + width,
                                         float(rect.get('x')) + float(rect.get('width')) - 17,
                                         (mobile, t.text, ET.tostring(t, encoding='unicode')))
                wrapped = [t for t in texts if t.get('data-full-label')]
                if mobile:
                    english = [t.text for t in wrapped
                               if t.get('data-full-label') == 'Accounts Receivable Balance']
                    self.assertEqual(' '.join(english), 'Accounts Receivable Balance')
                for label in (fg['tiles'][0]['label'], fg['tiles'][1]['label']):
                    segments = [t.text for t in wrapped if t.get('data-full-label') == label]
                    if segments:
                        self.assertEqual(''.join(segments), label)

    def test_native_kpi_rejects_unreadable_editorial_labels_instead_of_overflow(self):
        from source_publication import render_exhibit
        fg = copy.deepcopy(next(f for f in self.story['figures'] if f['family'] == 'kpi_board'))
        fg['adaptive_layout'] = 'KPI_TILE_WRAP_V2'
        fg['tiles'][0]['label'] = '未能缩短的财务指标名称' * 12
        with self.assertRaisesRegex(ValueError, 'KPI_TILE_LABEL_UNREADABLE'):
            render_exhibit(self.ledger, fg, True,
                           {'issuer': '300394', 'pdf_sha256': self.sha},
                           fg['question'], self.ledger['issuer']['fiscal_period'])

    def test_native_kpi_refuses_unreadable_numbers_instead_of_overlapping_a_neighbor(self):
        from decimal import Decimal as D
        from exhibits import render_kpi_board
        tile = {'label': '营业收入', 'kind': 'money',
                'value': D(10) ** 20, 'prior': D(10) ** 19,
                'value_ref': 'rev', 'prior_ref': 'rev_prior',
                'period': '2026H1', 'prior_period': '2025H1'}
        with self.assertRaisesRegex(ValueError, 'KPI_TILE_VALUE_UNREADABLE'):
            render_kpi_board([tile], '本期重要财务指标', mobile=True,
                             adaptive_layout='KPI_TILE_WRAP_V2',
                             issuer='300394', period='2026H1', pdf_sha256=self.sha)
        with self.assertRaisesRegex(ValueError, 'KPI_UNKNOWN_ADAPTIVE_LAYOUT'):
            render_kpi_board([tile], '本期重要财务指标', mobile=True,
                             adaptive_layout='UNSUPPORTED_MODE',
                             issuer='300394', period='2026H1', pdf_sha256=self.sha)

    def test_legacy_kpi_does_not_change_its_svg_without_explicit_opt_in(self):
        from source_publication import render_exhibit
        fg = copy.deepcopy(next(f for f in self.story['figures'] if f['family'] == 'kpi_board'))
        identity = {'issuer': '300394', 'pdf_sha256': self.sha}
        baseline = render_exhibit(self.ledger, fg, True, identity,
                                  fg['question'], self.ledger['issuer']['fiscal_period'])
        fg['adaptive_layout'] = None
        self.assertEqual(render_exhibit(self.ledger, fg, True, identity,
                                        fg['question'], self.ledger['issuer']['fiscal_period']), baseline)
        self.assertNotIn('KPI_TILE_WRAP_V2', baseline)

    def test_a_negative_kpi_is_never_drawn_in_the_positive_colour(self):
        # 300570 H1: operating cash flow turned negative; its micro bar must be red, and the audit enforces it
        html = (ROOT / 'public/300570.html').read_text()
        svg = next(s for s in re.findall(r'<svg\b.*?</svg>', html, flags=re.S) if 'SOURCE_KPI_BOARD_V1' in s and 'editorial-1040' in s)
        check_editorial_svg(svg, issuer='300570', pdf_sha256=re.search(r'data-original-pdf-sha256="([a-f0-9]{64})"', svg).group(1))
        neg = re.search(r'<rect [^>]*fill="#C2362E"[^>]*data-micro-value="-[0-9.]+"', svg)
        self.assertIsNotNone(neg)
        with self.assertRaisesRegex(ValueError, 'KPI_NEGATIVE_COLOUR'):
            check_editorial_svg(svg.replace(neg.group(0), neg.group(0).replace('#C2362E', '#3F4650')), issuer='300570',
                                pdf_sha256=re.search(r'data-original-pdf-sha256="([a-f0-9]{64})"', svg).group(1))

    def test_wrong_issuer_is_refused(self):
        with self.assertRaises(ValueError):
            self.audit(self.svgs[0].replace('data-issuer="300394"', 'data-issuer="300308"'))

    def test_signed_claims_never_print_a_hand_typed_plus_before_a_negative(self):
        from source_publication import expand_claims
        page = PAGE.read_text()
        self.assertNotIn('+-', page)
        self.assertIn('-0.90%', page)  # 2026Q2 single-quarter revenue YoY is negative; narrative must say so
        story = copy.deepcopy(self.story)
        story['probe'] = '{{q2_rev_yoy}}|{{q1_rev_yoy}}'
        self.assertEqual(expand_claims(story, self.ledger)['probe'], '-0.90|+40.82')
        story['quantified_claims']['q2_rev_yoy']['signed'] = 'yes'
        with self.assertRaisesRegex(ValueError, 'CLAIM_SIGN'):
            expand_claims(story, self.ledger)

    def test_yoy_of_same_year_differences_rejects_hostile_claims(self):
        check_cross_period_claims(self.ledger, self.story)
        good = self.story['quantified_claims']['q2_rev_yoy']
        hostile = {
            # prior part of the numerator differs from the denominator
            'denominator_mismatch': dict(good, denominator=[['rev_prior', 1], ['qone:rev_prior', -1]]),
            # current part mixes in a prior-year cell: no longer one later fiscal year
            'mixed_years': dict(good, expression=[['rev', 1], ['qone:rev_prior', -1], ['q3_rev', -1],
                                                  ['rev_prior', -1], ['qone:rev_prior', 1], ['q3_rev_prior', 1]]),
        }
        for name, spec in hostile.items():
            story = copy.deepcopy(self.story)
            story['quantified_claims']['q2_rev_yoy'] = spec
            with self.subTest(case=name), self.assertRaises(ValueError):
                check_cross_period_claims(self.ledger, story)


if __name__ == '__main__':
    unittest.main()
