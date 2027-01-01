"""Source-only bank authoring for the existing offline V2 publisher."""
from decimal import Decimal as D
import re
import analysis_workbook as aw
from comparison_basis import period_label


def verify_cells(doc, ledger, keys):
    """Second, physical-box read. A joint table must explicitly put group first."""
    from delivery_audit import read_cell, squash
    from statement_extract import EXPENSE_KEYS
    units = {'元':1, '千元':1000, '万元':10000, '百万元':1000000}
    facts = ledger['facts']
    for key in sorted(keys):
        row = facts[key]
        if (row.get('extraction') != 'STATEMENT_EXTRACT_CANON_V1' or
                row['scope'] != 'consolidated' or row['classification'] != 'DISCLOSED' or
                row['source_sha256'] != ledger['source']['original_bytes_sha256']):
            raise ValueError('BANK_SOURCE_SCOPE '+key)
        cell, = row['source_cells']
        from statement_pages import printed_page
        page = printed_page(doc[row['page']-1])
        prefix = squash(page.get_textbox((0, 0, page.rect.width, cell['bbox'][1])))
        if row['table'] not in prefix:
            from table_evidence import statement_link
            link=statement_link(doc,ledger,row,prefix)
            if link and link==ledger.get('table_evidence',{}).get('links',{}).get(key):
                prefix=link['header']
        if row['table'] not in prefix or not row['table'].startswith('合并'):
            raise ValueError('BANK_TABLE_HEADER '+key)
        if '及' in row['table'] and not re.search('本?集团.*?本(?:银行|行)', prefix):
            raise ValueError('BANK_GROUP_COLUMN '+key)
        scales = set(re.findall(r'(?:单位[：:]?(?:人民币)?|人民币)(百万元|万元|千元|元)',prefix))
        if scales != {row['source_unit']} or D(cell.get('unit_scale','1')) != units[row['source_unit']]:
            raise ValueError('BANK_SCALE '+key)
        amount = read_cell(page, cell) * D(cell.get('unit_scale','1'))
        if cell.get('sign_flipped'):
            if key.removesuffix('_prior') not in EXPENSE_KEYS or (amount > 0 and key.removesuffix('_prior') != 'income_tax'):
                raise ValueError('BANK_SIGN '+key)
            amount = -amount
        if amount != D(row['yuan']):
            raise ValueError('BANK_ORIGINAL_CELL '+key)
        base = key.removesuffix('_prior')
        if base in COMPONENTS:
            check_component(doc, ledger, base, key, page, prefix)
        if key.endswith('_prior') and base in facts:
            peer = facts[key[:-6]]
            if peer['page'] != row['page'] or peer['source_cells'][0]['bbox'][0] >= cell['bbox'][0]:
                raise ValueError('BANK_COLUMN_ORDER '+key)


def quality_quote(doc):
    """Require an explicit reporting-date sentence, never a subgroup rate."""
    pattern = re.compile(r'截至报告期末[，,](?:本集团|公司|本行)不良贷款率(?:为)?[0-9.]+[%％][，,]'
                         r'(?:与上年末持平|较上年末(?:上升|下降)[0-9.]+ *个百分点)')
    for page, source in enumerate(doc, 1):
        text = ' '.join(source.get_text().split())
        match = pattern.search(text)
        if match:
            return dict(page=page, text=match.group())
    return None


COMPONENTS = ('tax_surcharge','admin_fin','credit_impairment','asset_impairment','other_business_cost')


def paired_header(header, period, joint):
    year=period[:4]
    years=[year,str(int(year)-1)]
    if period.endswith('H1') and re.search('季度|三个月|九个月|十二个月|1[-至—](?:3|9|12)月',header):
        return False
    if joint and not re.search('集团.*?本(?:银行|行)',header):
        return False
    if re.search('上期(?:发生额|金额|数)?本期',header) and not joint:
        return False
    column_text=re.split(r'集团.*?本(?:银行|行)',header,maxsplit=1)[-1] if joint else header
    # Compare complete printed date ranges, not just the two last year tokens
    # (both tokens can belong to the comparison column).
    ranges = re.findall(r'自?(20\d\d)年(\d+)月(\d+)日至(20\d\d)年(\d+)月(\d+)日', column_text)
    if not joint and len(ranges) >= 2:
        end = {'H1':(6,30), 'FY':(12,31), 'Q1':(3,31), '9M':(9,30)}.get(period[4:])
        return bool(end and all(a == b == y and (int(m), int(d)) == (1,1)
                                and (int(em), int(ed)) == end
                                for (a,m,d,b,em,ed),y in zip(ranges[-2:], years)))
    if re.findall(r'20[0-9]{2}(?=年)',column_text)[-4 if joint else -2:]==years*(2 if joint else 1):
        return True
    pair=r'本期(?:发生额|金额|数)?上期(?:发生额|金额|数)?'
    return (period.endswith('H1') and set(re.findall(r'20[0-9]{2}(?=年)',header))=={year}
            and re.search(year+r'年(?:半年度|上半年|1[-至—]6月|6月30日止六个月)',header)
            and len(re.findall(pair,header))==(2 if joint else 1)
            and not re.search(r'季度|三个月|九个月|十二个月|母公司',header))


def component_rows(rows, label, box):
    from fin_intake import squash
    matches=[]
    for i,r in enumerate(rows):
        if not any(c['bbox']==box for c in r['numbers']):
            continue
        own=squash(r['label'])
        # Never borrow a caption across another row with numbers.
        labels={own}
        for j in (i-1,i+1):
            if 0<=j<len(rows) and not rows[j]['numbers'] and abs(r['y']-rows[j]['y'])<=18:
                other=squash(rows[j]['label'])
                labels.add(other+own if j<i else own+other)
        if squash(label) in labels:
            matches.append(r)
    return matches


def check_component(doc, ledger, base, key, page, prefix):
    """Use the subtotal's printed columns, never the count of nonempty cells."""
    from fin_intake import rows_on_page, squash
    facts = ledger['facts']
    row = facts[key]
    joint = '及' in row['table']
    header = prefix.split(row['table'],1)[1]
    if not paired_header(header,ledger['issuer']['fiscal_period'],joint):
        raise ValueError('BANK_GROUP_PERIOD '+key)
    if 'opex_total' not in facts or 'opex_total_prior' not in facts:
        raise ValueError('BANK_AGGREGATE_INCOMPLETE')
    anchors = [facts['opex_total'+s] for s in ('','_prior')]
    xs = [a['source_cells'][0]['bbox'][2] for a in anchors]
    side = int(key.endswith('_prior'))
    cell = row['source_cells'][0]
    if (any(row[k] != anchors[side][k] for k in ('table','page','period','source_unit'))
            or abs(cell['bbox'][2]-xs[side]) > 10):
        raise ValueError('BANK_COMPONENT_COLUMN '+key)
    lines = component_rows(rows_on_page(page),row['source_row_label'],cell['bbox'])
    if len(lines)!=1:
        raise ValueError('BANK_COMPONENT_ROW '+key)
    missing = base+('' if side else '_prior')
    if missing in facts:
        return
    opposite = [c['printed'] for c in lines[0]['numbers'] if abs(c['bbox'][2]-xs[1-side])<=10]
    if opposite in (['0'],['0.00']):
        return
    if opposite not in (['-'],['—'],['–']):
        raise ValueError('BANK_MISSING_CELL '+missing)
    # A second consolidated schedule must independently corroborate the
    # empty period and the populated amount. Closure alone is insufficient.
    if sum(k in facts or k+'_prior' in facts for k in COMPONENTS if k+('' if side else '_prior') not in facts)>1:
        raise ValueError('BANK_ZERO_AMBIGUOUS '+missing)
    if zero_evidence(doc, ledger, row, side, cell, strict=True):
        return
    raise ValueError('BANK_ZERO_UNPROVEN '+missing)


def zero_evidence(doc, ledger, row, side, cell, *, strict=False):
    try:
        return _group_zero(doc, ledger, row, side, cell)
    except ValueError:
        if strict:
            raise
        return False


def _group_zero(doc, ledger, row, side, cell):
    """A dash is unknown until another group schedule explicitly prints zero."""
    from fin_intake import rows_on_page, squash
    issuer, facts = ledger['issuer'], ledger['facts']
    name = squash(issuer.get('name',''))
    period = issuer['fiscal_period']
    year = int(period[:4])
    duration = {'H1':r'半年度|半年报|六个月|6个月|1[-至—]6月',
                'FY':r'年度报告|十二个月|12个月|1[-至—]12月',
                'Q1':r'第一季度|1[-至—]3月', '9M':r'前三季度|九个月|1[-至—]9月'}[period[4:]]
    def units(text):
        return set(re.findall(r'(?:单位[:：]?(?:人民币)?|人民币)(百万元|万元|千元|元)', text))
    def numeric(c):
        v = c['printed'].replace(',','').replace('−','-')
        if re.fullmatch(r'[(（][0-9.]+[)）]',v):v='-'+v[1:-1]
        return D(v) if re.fullmatch(r'[-+]?\d+(?:\.\d+)?', v) else None
    if not name or row.get('scope') != 'consolidated':
        return False
    proven = 0
    for n, page in enumerate(doc,1):
        if n == row['page']:
            continue
        text = squash(page.get_text())
        if '将净利润调节为经营活动' in text and '营业利润' not in text:
            continue  # Indirect cash-flow add-backs are not income statement rows.
        if name not in text or not re.search(duration,text):
            continue
        if any('股份有限公司' in line and '报告' in line and name not in squash(line)
               for line in page.get_text().splitlines()):
            continue
        if re.search(r'母公司利润表|本银行利润表|季度报告摘要|年度报告摘要',text):
            continue
        if period.endswith('H1') and re.search(r'季度|三个月|九个月|十二个月|1[-至—](?:3|9|12)月|(?:3|9|12)月(?:30|31)日止',text):
            continue
        titles = re.findall(r'(20\d{2})年(?:半年度|年度|第一季度|第三季度)报告',text)
        if any(int(y) != year for y in titles):
            continue
        if period.endswith('H1') and any(
            int(start) != 1 or int(end) != 6
            for start,end in re.findall(r'年(\d{1,2})月?[-至—](\d{1,2})月', text)
        ):
            continue
        scale = units(text)
        if not scale and n > 1:
            prev = squash(doc[n-2].get_text())
            if name in prev and re.search(duration,prev) and '续' in text and '本集团' in prev:
                scale = units(prev)
        if scale != {row['source_unit']}:
            continue
        rows = rows_on_page(page)
        lookup = [r for r in rows if squash(r['label']) == squash(row['source_row_label'])]
        if not lookup:
            continue
        years = re.findall(r'20\d{2}(?=年)',text)
        expected=[str(year),str(year-1)]
        joint = bool(re.search(r'本集团.*?本(?:银行|行)',text))
        if years[-4 if joint else -2:] != expected*(2 if joint else 1) and not paired_header(text,period,joint):
            continue
        if len(lookup)!=1:
            raise ValueError('BANK_CONFLICT_DUPLICATE')
        cells=lookup[0]['numbers']
        if joint and len(cells)!=4 or not joint and (len(cells) not in (2,3) or re.search('本银行|母公司|本行利润表',text)):
            continue
        if len(cells)==3 and not re.search('变动|增减|同比',text):
            continue
        def matches(label,key):
            hits=[r for r in rows if squash(r['label']).lstrip('一二三四五、')==label]
            if not hits:return None
            if len(hits)!=1 or len(hits[0]['numbers'])!=len(cells):
                raise ValueError('BANK_CONFLICT_ANCHOR '+key)
            return all(key+s in facts and numeric(c) is not None and
                    numeric(c)*D(cell['unit_scale'])==D(facts[key+s]['yuan'])
                    for s,c in zip(('','_prior'),hits[0]['numbers']))
        # A management discussion without both anchors cannot prove a zero.
        # A conflicting value next to a matching revenue anchor still blocks.
        revenue=matches('营业收入','rev')
        operating=matches('营业利润','operating_profit')
        if revenue and (numeric(cells[side]) is None or numeric(cells[side])*D(cell['unit_scale'])!=D(row['yuan'])
                        or numeric(cells[1-side]) not in (None,0)):
            raise ValueError('BANK_CONFLICT_NONZERO_OR_SIGN')
        if not (revenue and operating):
            if (revenue is False or operating is False) and (joint or '本集团' in text or len(cells)==3):
                raise ValueError('BANK_CONFLICT_ANCHOR')
            continue
        zero=numeric(cells[1-side])
        proven += int(zero == 0)
    if proven>1:
        raise ValueError('BANK_CONFLICT_DUPLICATE_PROOF')
    return proven == 1


def same_expense_table(doc,anchor,row,issuer):
    if anchor['page']==row['page']:
        return True
    from fin_intake import squash
    first,last=sorted((anchor['page'],row['page']))
    if last!=first+1:
        return False
    for page in (first,last):
        text=squash(doc[page-1].get_text())
        title=anchor['table']
        if (issuer['name'] not in text or title not in text or '人民币'+anchor['source_unit'] not in text
                or not re.search(r'本集团本(?:银行|行)',text)
                or not paired_header(text,issuer['fiscal_period'],True)
                or (page==last and not re.search(re.escape(title)+r'[（(]续[）)]',text))):
            return False
    return True


def expense_evidence(doc,ledger):
    """A group subtotal can support a residual, never an undisclosed component."""
    facts=ledger['facts']
    keys=[k for k in facts if k.removesuffix('_prior') in COMPONENTS]
    missing=[]
    for key in keys:
        try:
            verify_cells(doc,ledger,[key])
        except ValueError as exc:
            if not str(exc).startswith('BANK_ZERO_UNPROVEN '):
                raise
            missing.append(str(exc).split()[1])
    if not missing:
        check_expenses(facts)
        return None
    if len(missing)!=1 or missing[0].removesuffix('_prior') in ('credit_impairment','admin_fin'):
        raise ValueError('BANK_AGGREGATE_SCOPE')
    core=('rev','operating_profit','opex_total','admin_fin','credit_impairment')
    required=[k+s for k in core for s in ('','_prior')]
    if any(k not in facts for k in required):
        raise ValueError('BANK_AGGREGATE_INCOMPLETE')
    verify_cells(doc,ledger,required)
    periods=[]
    for side,suffix in enumerate(('', '_prior')):
        rows={k:facts[k+suffix] for k in core}
        anchor=rows['opex_total']
        period=ledger['issuer']['fiscal_period' if not side else 'comparative_period']
        for key,row in rows.items():
            if (row['type']!='flow' or row['period']!=period or row['unit']!='元'
                    or any(row[x]!=anchor[x] for x in ('table','source_unit'))
                    or not same_expense_table(doc,anchor,row,ledger['issuer'])
                    or abs(row['source_cells'][0]['bbox'][2]-anchor['source_cells'][0]['bbox'][2])>10):
                raise ValueError('BANK_AGGREGATE_BASIS '+key)
        v={k:D(row['yuan']) for k,row in rows.items()}
        credit=-aw.bank_loss_sign(facts,'credit_impairment'+suffix)*v['credit_impairment']
        remainder=v['opex_total']-credit-v['admin_fin']
        if v['rev']-v['opex_total']!=v['operating_profit'] or remainder<0:
            raise ValueError('BANK_AGGREGATE_CLOSURE')
        # Cross-check every printed expense without creating a fact for a dash.
        known=sum(D(facts[k+suffix]['yuan'])*(-aw.bank_loss_sign(facts,k+suffix)
                  if k.endswith('_impairment') else 1) for k in COMPONENTS
                  if k not in ('admin_fin','credit_impairment') and k+suffix in facts)
        if known!=remainder:
            raise ValueError('BANK_EXPENSE_COMPONENT_MISMATCH '+suffix)
        periods.append(dict(period=period,page=anchor['page'],total=str(v['opex_total']),
                     credit=str(credit),admin=str(v['admin_fin']),unallocated=str(remainder),
                     ex_credit=str(remainder+v['admin_fin'])))
    return dict(type='BANK_GROUP_UNALLOCATED_V1',scope='aggregate_only',unit='元',
                unresolved=missing,periods=periods)


def check_expenses(facts):
    for suffix in ('', '_prior'):
        subtotal = facts['opex_total'+suffix]
        # Only normal expenses are flipped at ingestion. Impairments
        # retain the printed sign, including the opposite sign on reversals.
        total = D(0)
        for k in COMPONENTS:
            if k+suffix not in facts:
                continue
            row = facts[k+suffix]
            sign = -aw.bank_loss_sign(facts, k+suffix) if k.endswith('_impairment') else 1
            total += D(row['yuan'])*sign
        if total != D(subtotal['yuan']):
            raise ValueError('BANK_EXPENSE_COMPONENT_MISMATCH '+suffix)


def compile_bank(ledger, wb, doc):
    import v2_builder as vb
    import fact_fields
    fact_fields.require(ledger)
    book = aw.Book(ledger)
    proof = wb['bank_revenue']
    if proof['status'] != 'EXACT' or wb.get('profit_bridge',{}).get('closure') != 'EXACT':
        raise ValueError('BANK_TWO_PERIOD_CLOSURE')
    issuer = ledger['issuer']
    period = issuer['fiscal_period']
    draft = vb.offline_draft(ledger, vb.rc.assess(ledger))
    specs = {f['id']:f for f in draft['figure_candidates']}
    if not {'bank-profit-flow','nii-change','balances','performance'} <= specs.keys():
        raise ValueError('BANK_REQUIRED_EXHIBITS')
    keys = ({r['key'] for r in proof['rows']} - {'noninterest'}) | set(proof.get('verified_pairs',[])) | {
        'fin_interest_income','fin_interest_expense','credit_impairment','opex_total','admin_fin',
        'operating_profit','nonop_income','nonop_expense','pretax','income_tax','net_profit',
        'parent_net','loans','deposits','assets','liabilities','equity'}
    if 'nci' in book.facts or 'nci_prior' in book.facts:
        keys.add('nci')
    values = {k:book.pair(k,book.facts.get(k,{}).get('type')) for k in keys}
    if not all(values.values()):
        raise ValueError('BANK_INCOMPLETE_PAIRS')
    for i in (0,1):
        v = {k:p[i] for k,p in values.items()}
        if (v['assets']!=v['liabilities']+v['equity'] or v['rev']-v['opex_total']!=v['operating_profit']
            or v['operating_profit']+v['nonop_income']-v['nonop_expense']!=v['pretax']
            or v['pretax']-v['income_tax']!=v['net_profit']
            or v['net_profit']-v.get('nci',0)!=v['parent_net']):
            raise ValueError('BANK_PROFIT_OR_BALANCE_IDENTITY')
    support = sorted(keys | {k+'_prior' for k in keys})
    verify_cells(doc, ledger, support)
    if proof.get("basis")=="DISCLOSED_PARTITION":
        from table_evidence import noninterest_total
        if noninterest_total(doc,ledger)!=ledger['table_evidence']['income_partition']:
            raise ValueError("BANK_PARTITION_DRIFT")
    evidence=expense_evidence(doc,ledger)
    if evidence:
        ledger['bank_expense_evidence']=evidence
    sides = [('利息收入','fin_interest_income',1),('利息支出','fin_interest_expense',-1)]
    def delta(k):
        a,b=values[k]
        return a-b
    sides.sort(key=lambda side:-abs(delta(side[1])))
    (label,key,sign),(other,alt,weight)=sides
    net = delta('nii')
    if not net or abs(delta(key)) == abs(delta(alt)):
        raise ValueError('BANK_NO_UNIQUE_INTEREST_DRIVER')
    direction='增加' if net>0 else '减少'
    title='净利息收入为何'+direction+'？'
    answer='净利息收入'+direction+'，'+label+('上升' if delta(key)>0 else '下降')+'的影响更大。'
    rival=other+'变化也会改变净额，但其绝对贡献小于'+label+'。仍需平均余额与分项利率区分规模和定价。'
    daily=ledger.get('table_evidence',{}).get('daily')
    if daily:
        rival=other+'的变化有抵消作用。' if delta(key)*delta(alt)>0 else other+'也同向影响净额。'
        rival+='日均余额可以拆出规模影响，剩余部分仍包含客户结构和计息天数变化。'
    limit='利息收入减利息支出逐期核对。支出变动取反，净额占收息比不能替代净息差。'
    suffix={'Q1':'H1','H1':'9M','9M':'FY','FY':'Q1'}[period[4:]]
    future=str(int(period[:4])+int(suffix=='Q1'))+suffix
    test=period_label(future)+'若'+label+'对净利息收入的同比贡献'+('不再为正' if net>0 else '不再为负')+'，撤回主因延续判断。'
    calculations=[aw.yoy_calc(ident,[(k,s)],book) for ident,(_,k,s) in zip(('driver','rival'),sides)]
    thesis=dict(id='interest', question=title, conclusion=answer, mechanism=limit, strongest_alternative=rival,
                evidence_status='ACCOUNTING_ATTRIBUTION', calculations=calculations, source_fact_keys=support,
                argument=dict(driver='driver',rival='rival'),
                discriminating_evidence=dict(status='SOURCE_FACTS',source_fact_keys=[alt,alt+'_prior']),
                next_disclosure_test=dict(period=future,metric=label+'对净利息变动的贡献',metric_terms=[[key,sign]],
                  baseline_calc='driver',baseline_yuan=calculations[0]['expected_yuan'],threshold_yuan='0',
                  operator='LE' if net>0 else 'GE',comparison=str(int(future[:4])-1)+suffix,
                  period_alignment='NEXT_YTD_VS_PRIOR_YEAR_SAME_INTERVAL',falsifies_when=test))
    claims={k:dict(expression=[[k,1],[k+'_prior',-1]],scale=100000000,decimals=4,signed=True)
            for k in ('nii','rev','fee_net','credit_impairment','parent_net','opex_total','income_tax')}
    claims['credit_impairment']['expression']=aw.bank_credit_calc(book)['terms']
    claims.update({c['id']:dict(expression=c['terms'],scale=100000000,decimals=4,signed=True) for c in calculations})
    questions=[
        (['nii','fee_net'],'本期合并净利息收入 [y:nii] 亿元、手续费及佣金净收入 [y:fee_net] 亿元。其余净收入为营业收入扣除两项之差，不是同比增量。'),
        (['rev','parent_net'],'营业收入变动 {{rev}} 亿元，归母利润变动 {{parent_net}} 亿元。投资收益和估值变化不能外推为稳定息差。'),
        (['opex_total','income_tax'],'营业支出同比变动 {{opex_total}} 亿元，所得税变动 {{income_tax}} 亿元。两项在利润桥中均按减项处理。'),
        (['credit_impairment','loans'],'信用减值损益同比影响 {{credit_impairment}} 亿元，已含在营业支出内。须结合逾期迁徙、核销和拨备覆盖判断资产质量。'),
        (['fin_interest_income','fin_interest_expense'],limit),
        (['loans','deposits'],'期末贷款账面额 [y:loans] 亿元，吸收存款 [y:deposits] 亿元。年初余额不能代替日均计息余额。'),
        (['equity','assets'],'期末权益 [y:equity] 亿元。账面权益与监管资本有别，仅凭权益未核实风险加权资产变化，不能据此判断扩表余量。'),
        ([key,key+'_prior'],test)]
    brief=aw.brief_draft(ledger,wb)
    brief.update(status='OFFLINE_RESEARCH',theses=[thesis],
        question_review={f'Q{i}':dict(decision='B',answer=a,source_fact_keys=k,thesis_id='interest')
                         for i,(k,a) in enumerate(questions,1)},
        editorial_selection=dict(version=2,lead_thesis_id='interest',candidates=[
            dict(question=title,decision='lead',source_fact_keys=aw.calc_keys(calculations),rationale=answer),
            dict(question='信用减值是否改变盈利方向？',decision='support',source_fact_keys=['credit_impairment','parent_net'],
                 rationale=questions[3][1])],lead_exhibit=dict(figure_id='nii-change',answer=answer,
            alternative='只比较净利息两期水平',tradeoff='并列收息和付息的有符号贡献，避免净额掩盖抵消。')),
        workbook_review={})
    for t in wb['tensions']:
        overlap=set(t['source_fact_keys']) & keys
        why=next((text for ks,text in questions if overlap.intersection(ks)),None)
        brief['workbook_review'][t['id']]=dict(decision='support' if why else 'defer',thesis_id='interest',
            reason=t['headline']+'。'+(why or '缺少与收付息主因同口径的直接证据，保留为待核线索。'))
    analysis='由 [y:nii_prior] 亿元变为 [y:nii] 亿元。'+label+'贡献 {{driver}} 亿元，'+other+'贡献 {{rival}} 亿元。'
    choices=[
        ('bank-profit-flow','营业收入怎样转为营业利润？',questions[0][1],'营业收入 [y:rev] 亿元扣除营业支出 [y:opex_total] 亿元后，营业利润为 [y:operating_profit] 亿元。',questions[6][1]),
        ('nii-change',title,answer,analysis,rival),
        ('performance','收入与归母利润是否同步？',questions[1][1],questions[2][1],questions[3][1]),
        ('balances','期末贷款与存款较年初怎样变化？',questions[5][1],questions[6][1],limit)]
    if 'parent-profit-change' in specs:
        choices.insert(2,('parent-profit-change','哪些损益改变了归母增量？',questions[2][1],questions[3][1],questions[1][1]))
    figures=[]
    for ident,q,a,body,counter in choices:
        spec=specs[ident]
        fig=dict(id=ident,from_candidate=ident,question=q,takeaway=a,analysis=body,counter=counter,
                 trend=test if ident=='nii-change' else '下期按同一合并范围核对披露行和比较列。')
        if spec['family']=='signed_bridge':
            fig['adaptive_layout']='BRIDGE_LABEL_CLEARANCE_V1'
        figures.append(fig)
    draft.update(order=[f['id'] for f in figures],new_figures=figures,
        roles={f['id']:'primary' if i==0 else 'secondary' for i,f in enumerate(figures)},
        glance=[answer,questions[1][1],questions[3][1]])
    draft['article'].update(evidence_spread='SOURCE_BOUND_V1',title=title,deck=answer,
        thesis=dict(title='收息与付息的贡献',body=analysis+limit),quantified_claims=claims,
        essays=[dict(id='income',eyebrow='损益',title='从净收入到归母',paragraphs=[a for _,a in questions[:4]]),
                dict(id='funding',eyebrow='资产负债',title='期末规模与资本边界',paragraphs=[a for _,a in questions[4:7]]),
                dict(id='challenge',eyebrow='下一期验证',title='替代解释与下一期反证',paragraphs=['替代解释。'+rival,'下一期验证。'+test])],
        notes=[dict(theme=q['question'],pages=sorted({book.page(k) for k in ks}),finding=a,boundary=limit if i<3 else test)
               for i,(q,(ks,a)) in enumerate(zip(wb['question_matrix'],questions))],
        metrics=[dict(label=book.facts[k]['label'],value='[y:'+k+'] 亿元',context='上期 [y:'+k+'_prior] 亿元')
                 for k in ('nii','rev','parent_net')],
        accounting_identities=[dict(name='资产负债表',left='assets',right=[['liabilities',1],['equity',1]]),
                               dict(name='税后利润',left='net_profit',right=[['pretax',1],['income_tax',-1]])])
    if evidence:
        draft['article']['essays'][0]['paragraphs'].append(
            '集团营业支出扣除信用减值和业务及管理费后的余额只按组合列示。横杠没有独立零值证据，不推算缺失分项。')
    quote = quality_quote(doc)
    if quote:
        draft['article']['source_quotes'] = {'quality':quote}
        draft['article']['essays'][0]['paragraphs'].append(
            '公司对资产质量的说明为[quote:quality]。这是期末时点比率。信用减值损益覆盖整个期间及贷款以外资产，'
            '还需核查不良生成、核销与拨备转回，不能将减值变化全部归给贷款质量。')
    if daily:
        from economic_evidence import bank_copy
        copy=bank_copy(ledger,doc)
        article=draft['article']
        article.setdefault('calculations',[]).append('daily_interest')
        article['essays'][1]['paragraphs'][:0]=['[quote:daily_volume]','[quote:daily_rate]']
        if copy['daily_risk']:
            article['essays'][1]['paragraphs'].insert(2,'[quote:daily_risk]')
        bridge=next(f for f in figures if f['id']=='nii-change')
        bridge['trend']='下期若'+label+'的贡献换向、被另一项超过或与其并列，就不能沿用当前唯一主因。'
    attach_funding_evidence(doc, draft, issuer, values)
    from profit_drivers import attach
    attach(ledger,draft,doc,brief)
    return brief,draft


def attach_funding_evidence(doc, draft, issuer, values):
    article = draft['article']
    quotes = article.setdefault('source_quotes', {})
    year = issuer['fiscal_period'][:4]
    prior = issuer['comparative_period'][:4]
    for page, source in enumerate(doc,1):
        text = ' '.join(source.get_text().split())
        if ('计息负债' in text and '平均余额' in text and '日均余额' in text
                and '单位：人民币千元' in text and issuer['fiscal_period'].endswith('H1')
                and re.search(year+r' 年1-6 月 '+prior+r' 年1-6 月 平均余额 平均利率 平均余额 平均利率',text)):

            section = text.split('计息负债 ',1)[-1].split('净利息收入',1)[0]
            row = r' ([\d,]+) ([\d.]+)% ([\d,]+) ([\d.]+)%'
            deposits = re.search('吸收存款'+row, section)
            total = re.search('合计'+row, section)
            if deposits and total and all(D(m[1].replace(',',''))>D(m[3].replace(',','')) and
                    D(m[2])<D(m[4]) for m in (deposits,total)):
                for k,m in [('deposit_cost',deposits),('funding_cost',total)]:
                    quotes[k] = dict(page=page,text=m.group())
                article['essays'][1]['paragraphs'].append(
                    '管理账户日均余额与平均利率按本期、上年同期依次列示，金额单位为千元。存款行[quote:deposit_cost]，'
                    '计息负债[quote:funding_cost]。日均规模扩大本会抬高付息，存款和整体负债成本率下降抵消了这一压力。'
                    '披露利率已舍入，不用其倒算精确付息。下期若存款重定价放缓而日均负债继续扩张，少付利息的贡献可能收窄。')
                for figure in draft['new_figures']:
                    if figure['id']=='nii-change':
                        figure['counter'] = ('计息负债日均规模上升与付息下降方向相反。存款平均利率下降支持重定价解释，'
                                             '仍须区分产品结构变化与同类存款降价。详见资产负债分析。')
                break
    for page, source in enumerate(doc,1):
        text = ' '.join(source.get_text().split())
        match = re.search(r'截至报告期末，公司不良贷款余额[\d.]+ 亿元，较上年末增加[\d.]+ 亿元；不良贷款率[\d.]+%，\s*与上年末持平',text)
        if match:
            quotes['bad_balance'] = dict(page=page,text=match.group())
            article['essays'][0]['paragraphs'].append(
                '余额提供相反证据。[quote:bad_balance]。不良率持平仍可伴随问题贷款增加。下期应并看新增不良、核销和拨备覆盖，判断减值压力是否延后。')
            break

    for page, source in enumerate(doc,1):
        text = ' '.join(source.get_text().split())
        if not re.search(year+r' 年1-6 月 '+prior+r' 年1-6 月',text) or '单位：人民币千元' not in text:
            continue
        line = r' ([0-9,]+) [0-9.]+ ([0-9,]+) [0-9.]+'
        deposits = re.search('吸收存款及其他'+line,text)
        if not deposits:
            continue
        total = re.search('小计'+line,text[deposits.end():])
        def pair(m):
            return tuple(D(x.replace(',',''))*1000 for x in m.groups())
        if total and pair(total)==tuple(values['fin_interest_expense']):
            a,b = pair(deposits)
            x,y = pair(total)
            if y>x and b>a:
                for figure in draft['new_figures']:
                    if figure['id']=='nii-change':
                        figure['counter'] = ('第 '+str(page)+' 页吸收存款及其他少付占利息支出节约的[quote:deposit_share]。'
                                             '金额变化也受规模与结构影响，不能全部归为同类存款降价。')
                article.setdefault('calculations',[]).append('deposit_share')
                quotes['deposit_paid'] = dict(page=page,text=deposits.group())
                quotes['interest_paid'] = dict(page=page,text=total.group())
                article['essays'][1]['paragraphs'].append(
                    '利息支出按本期与上年同期列金额（千元）及占比。[quote:deposit_paid]，[quote:interest_paid]。'
                    '两期存款及其他支出之差占全部少付利息的[quote:deposit_share]。这是金额变动的贡献，不能把整项节约都归给存款降价。')
                break
    for page, source in enumerate(doc,1):
        text = ' '.join(source.get_text().split())
        if '补充监管指标' not in text or not re.search(year+r' 年.*?'+prior+r' 年.*?比上年末',text):
            continue
        for key,label in [('reserve_cover','拨备覆盖率'),('capital_ratio','资本充足率')]:
            m = re.search(' '+label+r' ([0-9.]+) ([0-9.]+) 下降([0-9.]+) 个百分点',text)
            if m and D(m[2])-D(m[1])==D(m[3]):
                quotes[key] = dict(page=page,text=m.group())
                article['essays'][0]['paragraphs'].append('期末与上年末对照，[quote:'+key+']。'+
                    ('每单位不良贷款对应的拨备减少，不能以不良率稳定推断风险缓冲不变。' if key=='reserve_cover' else
                     '资本相对风险加权资产的缓冲收窄。仍需拆分资本净额与风险加权资产，不能据此判断已触及监管红线。'))
