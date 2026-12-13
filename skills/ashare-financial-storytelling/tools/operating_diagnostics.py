"""Additional research questions from the primary, typed ledger. No second accounting model."""
from datetime import date
from decimal import Decimal as D
from comparison_basis import interval
from research_capabilities import pair_ok


def diagnostics(book, sector):
    """Period returns and non-annualised turnover, with reproducible inputs and missing-data limits."""
    start, end, _ = interval(book.basis['flow_current'])
    days = (date.fromisoformat(end) - date.fromisoformat(start)).days + 1
    rows = []

    def average(k):
        if not pair_ok(book.ledger, k, 'stock'):
            return None
        pair = book.pair(k, 'stock')
        return sum(pair) / 2 if pair and min(pair) >= 0 else None

    def ratio(name, label, numerator, denominator, multiplier, unit, keys, formula):
        ok = numerator is not None and denominator is not None and denominator > 0
        rows.append(dict(id=name, label=label, formula=formula, unit=unit,
                         numerator=str(numerator) if numerator is not None else None,
                         denominator=str(denominator) if denominator is not None else None,
                         multiplier=str(multiplier), source_fact_keys=keys,
                         pages=sorted({book.page(k) for k in keys if book.page(k)}),
                         value=str((numerator * multiplier / denominator).quantize(D('0.01'))) if ok else None,
                         status='DERIVED' if ok else 'MISSING_INPUT_OR_INVALID_DENOMINATOR'))
        return numerator * multiplier / denominator if ok else None

    assets, equity = average('assets'), average('parent_equity')
    profit = book.flow('parent_net')
    asset_keys = ['assets', 'assets_prior']
    equity_keys = ['parent_equity', 'parent_equity_prior']
    roe = ratio('roe', '期间归母净资产收益率', profit, equity, 100, '%', ['parent_net', *equity_keys],
                '归母净利润 ÷ 期初期末平均归母权益')
    if sector == 'bank':
        ratio('roa', '期间总资产收益率', book.flow('net_profit'), assets, 100, '%', ['net_profit', *asset_keys],
              '合并净利润 ÷ 平均总资产')
        return dict(days=days, rows=rows, note='未年化。简单平均余额计算，不能代替披露加权收益率或净息差。')

    rev, cost = book.flow('rev'), book.flow('cogs')
    margin = ratio('margin', '归母净利率', profit, rev, 100, '%', ['parent_net', 'rev'], '归母净利润 ÷ 营业收入')
    turnover = ratio('turnover', '期间总资产周转率', rev, assets, 1, '次', ['rev', *asset_keys], '营业收入 ÷ 平均总资产')
    leverage = ratio('leverage', '权益乘数', assets, equity, 1, '倍', asset_keys + equity_keys, '平均总资产 ÷ 平均归母权益')
    check = 'NOT_CHECKED'
    if None not in (roe, margin, turnover, leverage):
        if abs(margin * turnover * leverage - roe) > D('1e-16'):
            raise ValueError('DUPONT_NOT_RECONCILED')
        check = 'RECONCILED'
    net, cash = book.flow('net_profit'), book.flow('cfo')
    gap = net - cash if None not in (net, cash) else None
    ratio('accruals', '期间应计差额占平均资产', gap, assets, 100, '%', ['net_profit', 'cfo', *asset_keys],
          '（合并净利润 − 经营现金流量净额）÷ 平均总资产')
    cycle, inputs = [], []
    for key, label, divisor in [('ar', '应收账款', 'rev'), ('inventory', '存货', 'cogs'), ('ap', '应付账款', 'cogs')]:
        keys = [key, key + '_prior', divisor]
        inputs.extend(keys)
        cycle.append(ratio(key + '_days', label + '周转天数', average(key), rev if divisor == 'rev' else cost,
                           days, '天', keys, '平均' + label + ' × 实际天数 ÷ ' + ('营业收入' if divisor == 'rev' else '营业成本')))
    value = cycle[0] + cycle[1] - cycle[2] if None not in cycle else None
    ratio('ccc', '现金转换周期估算', value, D(1), 1, '天', list(dict.fromkeys(inputs)),
          '应收账款天数 + 存货天数 − 应付账款天数')
    return dict(days=days, rows=rows, dupont=check,
                note='杜邦三项乘积按未舍入值核对期间归母收益率，未年化，非公告加权口径。周转采用两端平均余额，收入和成本代替赊销与采购，未含票据。应计差额仅供追查现金调节，不能单独判定盈利失真。')
