"""Reproducible research questions shared by the analyst workbook and reader.

The two operands always have the same period, unit and scope. A prior-period
scenario is available only when EVERY input passes the comparison contract.
"""
from dataclasses import dataclass, replace
from decimal import Decimal as D

from research_capabilities import (ADJUSTED_CFO, fact_ok, financial_subsidiary_present,
                                   financial_subsidiary_separated, pair_ok, periods, sector_of)


@dataclass(frozen=True)
class Test:
    key: str
    question: str
    left: str
    right: str
    labels: tuple
    limit: str
    follow: str
    sign: int = -1
    check: str = ''


CASH = Test('cash', '合并净利润与经营现金相差多少？', 'net_profit', 'cfo',
            ('合并净利润', '经营现金净额', '利润与现金之差'),
            '正差表示利润高于经营现金。折旧、减值与营运资本都可能拉开差距。',
            '对照现金流量表补充资料。若差额收窄而经营性应收仍占用资金，需另查存货、应付和非现金损益。')
INVEST = Test('investment', '经营现金能覆盖长期资产购建吗？', 'cfo', 'cash_capex',
              ('经营现金净额', '购建长期资产付现', '购建后现金余量'),
              '只扣除购建长期资产付现，未计处置、并购、偿债与分红。负值本身不能证明融资困难。',
              '若余量转正，核对经营收现是否改善。仅由购建付现下降引起的转正，不能证明回款改善。')
QUALITY = Test('quality', '扣除非经常损益后，利润差多少？', 'parent_net', 'adjusted_parent',
               ('归母净利润', '扣非归母净利润', '非经常损益净影响'),
               '两者均为归母口径。差额是税后净影响，不能直接归因于某笔补助或资产处置。',
               '对照非经常性损益明细及所得税、少数股东影响。若扣非与归母变动方向相反，分开评估持续性。')
GROSS = Test('gross', '收入扣去营业成本后留下多少？', 'rev', 'cogs',
             ('营业收入', '营业成本', '毛利'),
             '按营业收入与营业成本计算。集团差额不能区分售价、销量与产品结构。',
             '核对同口径分部毛利增量。若收入增长最快的分部没有贡献最多毛利，须修正增长来源判断。')
INTEREST = Test('interest', '收息与付息，哪一端改变了净收入？', 'fin_interest_income', 'fin_interest_expense',
                ('利息收入', '利息支出', '净利息收入'),
                '收付息按损益表确认。净利息收入变动不能直接解释为净息差变化。',
                '分拆平均生息资产、收益率与计息负债成本。若净收入增加而净息差下降，检验规模扩张的影响。', check='nii')
SERVICE = Test('service', '保险服务收入扣除服务费用后剩多少？', 'insurance_revenue', 'insurance_expense',
               ('保险服务收入', '保险服务费用', '分保前服务差额'),
               '仅计算签发合同的两项差额。管理层保费、分出再保险、承保财务损益与投资收益均未计入。',
               '查合同服务边际释放、赔付和亏损合同变动。若差额改善仅来自赔付回落，不能据此判定新业务价值提高。')
MARKETS = Test('markets', '估值变动抵消了投资收益吗？', 'investment_income', 'fair_value',
               ('投资收益', '公允价值变动损益', '两项损益合计'),
               '投资收益可能含联营收益。两项合计未纳入对冲、利息及其他业务，不能代替自营利润。',
               '核对处置重分类、权益法损益和衍生工具附注。若剔除联营收益后变号，应撤回交易改善判断。', sign=1)
DELIVERY = Test('delivery', '结转收入能留下多少毛利？', 'rev', 'cogs',
                ('营业收入', '营业成本', '合并毛利'),
                '按合并口径计算，可能包含物业等业务。签约额、预收款和合同负债都不能当作结转收入。',
                '分项目复核交付、结转成本与存货跌价。若合并改善而开发分部毛利下降，检查交付结构和非开发业务。')

# A separated finance company: cash tests use the statement-bound trading-business CFO.
CASH_EX_FIN = replace(CASH, right=ADJUSTED_CFO, labels=('合并净利润', '经营现金净额（剔除合并现金表金融业务行）', '利润与现金之差'))
INVEST_EX_FIN = replace(INVEST, left=ADJUSTED_CFO, labels=('经营现金净额（剔除合并现金表金融业务行）', '购建长期资产付现', '购建后现金余量'))

MODELS = {'industrial': (CASH, INVEST, QUALITY, GROSS), 'bank': (INTEREST,),
          'insurance': (SERVICE,), 'securities': (MARKETS,), 'real_estate': (DELIVERY,)}


def evaluate(model, read):
    """read(key, prior) returns (Decimal yuan, physical page) or None."""
    keys = [model.left, model.right] + ([model.check] if model.check else [])
    result = dict(id=model.key, question=model.question, labels=model.labels, keys=keys,
                  sign=model.sign, boundary=model.limit, next_check=model.follow)
    for prior, field in ((False, 'current'), (True, 'prior')):
        cells = [read(k, prior) for k in keys]
        missing = [k for k, cell in zip(keys, cells) if cell is None]
        if missing:
            result[field + '_blocked'] = missing
            break
        a, b = (cell[0] for cell in cells[:2])
        total = a + model.sign * b
        if model.check and total != cells[2][0]:
            result[field + '_blocked'] = ['IDENTITY_MISMATCH', model.check]
            break
        if model in (INVEST, INVEST_EX_FIN, INTEREST, SERVICE, GROSS, DELIVERY) and b < 0:
            result[field + '_blocked'] = ['EXPENSE_SIGN_REVIEW', model.right]
            break
        result[field] = dict(yuan=list(map(str, (a, b, total))), pages=[cell[1] for cell in cells])
    if 'prior' in result:
        a, b, total = map(D, result['current']['yuan'])
        x, y, old = map(D, result['prior']['yuan'])
        effects = (a - x, model.sign * (b - y))
        if sum(effects) != total - old:
            raise ValueError('CHANGE_NOT_RECONCILED')
        # Each scenario replaces only one current operand, never both.
        result.update(change=str(total - old), effects=list(map(str, effects)),
                      hold_left=str(x + model.sign * b), hold_right=str(a + model.sign * y))
    return result


def analyse(ledger, blockers):
    sector = sector_of(ledger)
    basis = periods(ledger['issuer'])
    facts = ledger['facts']
    if not basis or any(x in blockers for x in (
            'ISSUER_MODEL_CONFLICTS_WITH_ORIGINAL_STATEMENT_FORMAT',
            'UNRECOGNIZED_SOURCE_STATEMENT_FORMAT',
            'FINANCIAL_ISSUER_WITH_GENERAL_STATEMENT_FORMAT_NEEDS_REVIEW')):
        return []
    if 'REAL_ESTATE_SIGNALS_REQUIRE_SECTOR_CONFIRMATION' in blockers:
        sector = 'real_estate'

    separated = (sector == 'industrial' and financial_subsidiary_present(ledger)
                 and financial_subsidiary_separated(ledger))

    def read(key, prior):
        if prior and not pair_ok(ledger, key):
            return None
        name = key + ('_prior' if prior else '')
        period = basis['flow_prior' if prior else 'flow_current']
        if not fact_ok(facts, name, 'flow', period):
            return None
        f = facts[name]
        derived_ok = key == ADJUSTED_CFO and separated  # rows re-summed from the same cash flow statement
        if (f.get('classification') != 'DISCLOSED' and not derived_ok) or type(f.get('page')) is not int or f['page'] < 1:
            return None
        return D(str(f['yuan'])), f['page']

    models = MODELS.get(sector, ())
    if 'FINANCIAL_BUSINESS_DOMINATES_GENERAL_FORMAT' in blockers:
        from research_capabilities import financial_business_sector
        models = MODELS.get(financial_business_sector(ledger), ())
    elif 'INDUSTRIAL_GROUP_FINANCIAL_SUBSIDIARY_SCOPE_NOT_SEGREGATED' in blockers:
        models = (QUALITY, GROSS)
    elif separated:
        models = (CASH_EX_FIN, INVEST_EX_FIN, QUALITY, GROSS)
    return [evaluate(model, read) for model in models]


BANK_LINES = [('nii', '净利息收入'), ('fee_net', '手续费及佣金净收入'),
             ('investment_income', '投资收益'), ('fair_value', '公允价值变动损益'),
             ('fx_gain', '汇兑损益'), ('other_business_rev', '其他业务收入'),
             ('asset_disposal', '资产处置收益'), ('other_income', '其他收益')]


def bank_revenue(book):
    """Only independently disclosed components can close the two revenue levels."""
    lines = BANK_LINES
    facts = book.facts
    required = ['rev', 'nii', 'fee_net', 'fin_interest_income', 'fin_interest_expense']
    present = [k for k, _ in lines if k in facts or k + '_prior' in facts]
    pairs = {k: book.pair(k) for k in dict.fromkeys(required + present)}
    missing = [k for k, pair in pairs.items() if not pair or any(
        facts[n].get('classification') != 'DISCLOSED' or not facts[n].get('page')
        for n in (k, k + '_prior'))]
    partition = book.ledger.get('table_evidence',{}).get('income_partition')
    if missing:
        # A partial pair is eligible only for the independently printed aggregate.
        # A rejected pair (wrong basis, period, source or unit) is never a missing cell.
        absent = [k+s for k in missing for s in ('', '_prior') if k+s not in facts]
        if (len(missing)!=1 or len(absent)!=1 or missing[0] in required+['investment_income','fair_value']
                or not partition or partition.get('unresolved') != absent
                or partition.get('dash',{}).get('printed') not in ('-', '—', '–')):
            return dict(status='INPUT_MISSING', keys=missing)
        from table_evidence import SCALES
        from statement_extract import value, AMOUNT
        cells = partition.get('cells', [])
        if (partition.get('unit') not in SCALES or not partition.get('page') or not book.basis
                or partition.get('periods') != [book.basis['flow_current'], book.basis['flow_prior']]
                or len(cells)!=3 or any(len(pair)!=2 or not all(AMOUNT.fullmatch(c.get('printed',''))
                                              for c in pair) for pair in cells)):
            return dict(status='INPUT_MISSING', keys=missing)
        digest = book.ledger['source']['original_bytes_sha256']
        for k in pairs:
            for s,period in zip(('', '_prior'), partition['periods']):
                if k+s in facts:
                    row = facts[k+s]
                    if (row.get('source_sha256')!=digest or not row.get('page') or
                            book._ok(k+s, 'flow', period) is None):
                        return dict(status='INPUT_MISSING', keys=[k+s])
    for i in (0, 1):
        if pairs['fin_interest_income'][i] - pairs['fin_interest_expense'][i] != pairs['nii'][i]:
            return dict(status='IDENTITY_MISMATCH', key='nii', column=i)
        if missing:
            side = ("","_prior")[i]
            rev, nii, other = [value(pair[i]["printed"])*SCALES[partition["unit"]] for pair in cells]
            known = [facts[k+side] for k in present if k!="nii" and k+side in facts]
            if (rev!=pairs["rev"][i] or nii!=pairs["nii"][i] or nii+other!=rev or
                    sum(D(f["yuan"]) for f in known)!=other or
                    any(f.get("period")!=partition["periods"][i] or f.get("scope")!="consolidated"
                        or f.get("classification")!="DISCLOSED" for f in known)):
                return dict(status="IDENTITY_MISMATCH",key="noninterest",column=i)
        elif sum(pairs[k][i] for k in present) != pairs['rev'][i]:
            return dict(status='IDENTITY_MISMATCH', key='rev', column=i)
    rows = []
    if missing:
        # This bridge uses only the two independently disclosed subtotals.
        p = partition["page"]
        a,b = [value(c["printed"])*SCALES[partition["unit"]] for c in partition["cells"][2]]
        for k,label,x,y,pg in (("nii","净利息收入",*pairs["nii"],facts["nii"]["page"]),
                              ("noninterest","非利息净收入",a,b,p),
                              ("rev","营业收入",*pairs["rev"],facts["rev"]["page"])):
            rows.append(dict(key=k,label=label,current=str(x),prior=str(y),change=str(x-y),pages=[pg,pg]))
        return dict(status="EXACT",basis="DISCLOSED_PARTITION",rows=rows,
                    unresolved=partition["unresolved"],verified_pairs=[k for k in present if pairs[k]])
    for key, label in lines + [('rev', '营业收入')]:
        if key in pairs:
            now, old = pairs[key]
            rows.append(dict(key=key, label=label, current=str(now), prior=str(old),
                             change=str(now-old), pages=[facts[n]['page'] for n in (key, key+'_prior')]))
    return dict(status='EXACT', rows=rows)


def funding_cover(book):
    """A current-column constraint. No restatement approval or YoY inference."""
    groups = (('op_inflow', 'op_outflow', 'cfo', None),
              ('invest_inflow', 'invest_outflow', 'cfi', 'cash_capex'),
              ('fin_inflow', 'fin_outflow', 'cff', 'dividend_interest'))
    evidence, cash = {}, {}
    for incoming, outgoing, net, component in groups:
        keys = [incoming, outgoing, net] + ([component] if component else [])
        for k in keys:
            f = book.facts.get(k, {})
            value = book.flow(k)
            if (value is None or f.get('classification') != 'DISCLOSED' or
                    f.get('measure_basis') != 'cf:'+k or not f.get('page') or
                    not f.get('source_row_label') or not f.get('source_sha256') or
                    f.get('source_sha256') != book.ledger['issuer'].get('filing_sha256')):
                return dict(status='MISSING_SOURCE', key=k)
            evidence[k] = dict(page=f['page'], row=f['source_row_label'], yuan=str(value))
            cash[k] = value
        if cash[incoming] - abs(cash[outgoing]) != cash[net]:
            return dict(status='IDENTITY_MISMATCH', key=net)
        if component and (cash[component]*cash[outgoing]<0 or abs(cash[component])>abs(cash[outgoing])):
            return dict(status='SIGN_OR_SUBTOTAL_CONFLICT', key=component)
    space = cash['cfo'] - abs(cash['cash_capex'])
    return dict(status='EXACT', evidence=evidence, after_capex_yuan=str(space),
                after_distribution_and_interest_yuan=str(space-abs(cash['dividend_interest'])))
