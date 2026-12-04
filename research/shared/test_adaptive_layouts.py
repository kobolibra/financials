"""Opt-in presentation layouts (VIS-127, VIS-128): new articles gain readability, history keeps its bytes."""
import unittest
from decimal import Decimal as D

import exhibits as X
from editorial_bridge import BRIDGE_LABEL_CLEARANCE, render_bridge
from editorial_geometry import check_editorial_svg

SHA = 'a' * 64
IDENT = dict(issuer='002415', period='2026H1', pdf_sha256=SHA)
ROWS = [dict(label='原材料', side='asset', prior=D('6237904706.69'), value=D('10304835730.05'),
             prior_ref='inv_raw_prior', value_ref='inv_raw'),
        dict(label='产成品', side='asset', prior=D('14307019021.95'), value=D('18646613858.66'),
             prior_ref='inv_finished_prior', value_ref='inv_finished')]
BRIDGE = [('上期归母净利润', D('5657349798.68'), 'start', 'parent_net_prior'),
          ('毛利变化', D('4497411308.66'), 'step', 'gp'),
          ('汇兑损益', D('-1201257502.15'), 'step', 'fx'),
          ('其余', D('-1057798155.08'), 'step', 'rest'),
          ('本期归母净利润', D('7895705450.11'), 'total', 'parent_net')]


class StockDeltaBalancesTests(unittest.TestCase):
    def test_default_bytes_do_not_change(self):
        a = X.render_stock_delta(ROWS, '存货', dates=['2025-12-31', '2026-06-30'], **IDENT)
        b = X.render_stock_delta(ROWS, '存货', dates=['2025-12-31', '2026-06-30'], layout=None, **IDENT)
        self.assertEqual(a, b)
        self.assertIn('data-axis-center="560"', a)
        self.assertNotIn('→ 103.05亿', a)

    def test_one_signed_desktop_uses_full_width_and_prints_both_balances(self):
        svg = X.render_stock_delta(ROWS, '存货', dates=['2025-12-31', '2026-06-30'],
                                   layout=X.STOCK_DELTA_BALANCES, **IDENT)
        self.assertIn('data-axis-center="400"', svg)
        self.assertIn('62.38亿 → 103.05亿', svg)
        self.assertEqual(check_editorial_svg(svg, issuer='002415', pdf_sha256=SHA)['status'], 'PASS')

    def test_phone_and_mixed_signs_keep_existing_axis(self):
        mixed = [ROWS[0], dict(ROWS[1], value=D('1'))]
        svg = X.render_stock_delta(mixed, '存货', dates=['2025-12-31', '2026-06-30'],
                                   layout=X.STOCK_DELTA_BALANCES, **IDENT)
        self.assertIn('data-axis-center="560"', svg)
        phone = X.render_stock_delta(ROWS, '存货', dates=['2025-12-31', '2026-06-30'], mobile=True,
                                     layout=X.STOCK_DELTA_BALANCES, **IDENT)
        self.assertEqual(phone, X.render_stock_delta(ROWS, '存货', dates=['2025-12-31', '2026-06-30'],
                                                     mobile=True, **IDENT))

    def test_unknown_layout_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'STOCK_DELTA_UNKNOWN_LAYOUT'):
            X.render_stock_delta(ROWS, '存货', dates=['2025-12-31', '2026-06-30'], layout='WIDE', **IDENT)


class BridgeLabelClearanceTests(unittest.TestCase):
    def test_default_bytes_do_not_change(self):
        for mobile in (False, True):
            a = render_bridge(BRIDGE, '桥', mobile=mobile, **IDENT)
            self.assertEqual(a, render_bridge(BRIDGE, '桥', mobile=mobile, layout=None, **IDENT))
            self.assertNotIn('paint-order', a)

    def test_connectors_sit_beneath_haloed_labels(self):
        svg = render_bridge(BRIDGE, '桥', mobile=True, layout=BRIDGE_LABEL_CLEARANCE, **IDENT)
        self.assertIn('paint-order="stroke"', svg)
        last_connector = svg.rfind('stroke-dasharray="3 4"')
        first_amount = svg.find('+44.97')
        self.assertLess(last_connector, first_amount)
        self.assertEqual(check_editorial_svg(svg, issuer='002415', pdf_sha256=SHA)['status'], 'PASS')

    def test_unknown_layout_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'BRIDGE_UNKNOWN_LAYOUT'):
            render_bridge(BRIDGE, '桥', layout='FANCY', **IDENT)


if __name__ == '__main__':
    unittest.main()


class LegacyCanonicalKeyTests(unittest.TestCase):
    def test_renamed_key_maps_to_the_name_older_ledgers_use(self):
        import source_publication
        self.assertEqual(source_publication.LEGACY_CANONICAL_KEYS, {'provision_liabilities': 'provisions'})
