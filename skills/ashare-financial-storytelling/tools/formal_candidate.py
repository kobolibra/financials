"""Compile the just-verified single-PDF analysis into the shared V2 publisher."""
from copy import deepcopy
from types import SimpleNamespace
import os
import re

from delivery import write


def supporting_tests(ledger, brief):
    """Only matched, nonzero contrasts can support a direction test."""
    from analysis_workbook import Book, calc_keys, yoy_calc
    from decimal import Decimal
    book = Book(ledger)
    period = ledger['issuer']['fiscal_period']
    next_period = str(int(period[:4])+1)+period[4:]
    candidates = [
        ('quality','归母增量有多少来自扣非之外？','parent_net','adjusted_parent',
         '非经常损益净影响','归母与扣非之差只衡量净影响，不能直接归因于某一项税前损益。',
         '经常利润也可能主导归母变化，应先比较两者的增量。'),
        ('conversion','现金兑现与利润增长同步吗？','cfo','net_profit',
         '经营现金减合并净利润的差额','经营净额与合并净利相减，观察现金兑现相对盈利的变化。',
         '折旧和减值也会拉开两者，不能直接归因于客户回款。'),
        ('reinvestment','购建后资金空间是扩大还是收缩？','cfo','cash_capex',
         '经营现金扣购建余量','从经营净流量中扣除购建付现，检验内部资金余量。',
         '购建付款时点可能变化，余量增加也不能直接认定经营改善。'),
        ('gross','新增收入能否覆盖成本变化？','rev','cogs',
         '营业毛利','收入变动扣除营业成本变动，衡量毛利额而非毛利率。',
         '收入规模扩大也可能掩盖毛利率下降，需对照两期单位盈利。')]
    for name, question, a, b, metric, mechanism, rival in candidates:
        if not book.pair(a) or not book.pair(b):
            continue
        contrast = yoy_calc(name, [(a,1),(b,-1)], book)
        amount = Decimal(contrast['expected_yuan'])
        if not amount:
            continue
        up = amount > 0
        calculations = [contrast, yoy_calc(a, [(a,1)], book), yoy_calc(b, [(b,1)], book)]
        keys = calc_keys(calculations)
        yield dict(id=name, question=question, mechanism=mechanism,
                   conclusion=metric+('同比扩大。' if up else '同比下降。'),
                   strongest_alternative=rival, evidence_status='ACCOUNTING_ATTRIBUTION',
                   source_fact_keys=keys, calculations=calculations, argument=dict(driver=a,rival=b),
                   discriminating_evidence=dict(status='SOURCE_FACTS',source_fact_keys=[b,b+'_prior']),
                   next_disclosure_test=dict(period=next_period,metric=metric+'同比变化',
                       baseline_calc=name, baseline_yuan=str(amount),threshold_yuan='0',
                       operator='LE' if up else 'GE',period_alignment='次年同长度累计对上年同期',
                       falsifies_when='次年同一累计区间若'+metric+('不再增加' if up else '不再减少')+'，则方向延续的判断失效。'))


def check_exhibit_value(figures):
    """Reject repeated data encodings or findings even if titles and IDs change."""
    from source_publication import cited
    seen, findings, analyses = set(), set(), set()
    for figure in figures:
        finding = re.sub(r'[\s，。！？、]', '', figure['takeaway'])
        analysis = re.sub(r'[\s，。！？、]', '', figure.get('analysis', ''))
        if analysis and analysis in analyses:
            raise ValueError('FORMAL_REDUNDANT_ANALYSIS '+figure['id'])
        analyses.add(analysis)
        keys = frozenset(cited(figure))
        signature = (figure['family'],keys)
        if finding in findings or (keys and signature in seen):
            raise ValueError('FORMAL_REDUNDANT_EXHIBIT '+figure['id'])
        findings.add(finding)
        seen.add(signature)


def stock_copy(spec, claims):
    """Generate only from the balance pairs actually included in the exhibit."""
    rows = []
    for label, _, opening, closing in spec['items']:
        name = 'stock_change_' + closing
        claims[name] = dict(expression=[[closing, 1], [opening, -1]],
                            scale=100000000, decimals=4, signed=True)
        rows.append(label + ' {{' + name + '}} 亿元')
    return dict(takeaway='期末减年初，' + '，'.join(rows) + '。',
                analysis='资产余额增加或负债余额减少，通常意味着经营占用增加。应逐项核对账期和结算时点。',
                counter='经营性应收、应付调节覆盖的项目与单项余额不同，不能用余额差直接推算经营现金。',
                trend='下期对照余额、回款及付款节奏，核实资金占用是否延续。')


def cash_conversion(ledger,claims):
    """Reconcile both columns before building a change bridge from original cells."""
    from decimal import Decimal as D
    from delivery_research import WC
    from research_capabilities import pair_ok
    keys=ledger.get('cash_reconciliation_keys',[])
    facts=ledger['facts']
    if (not set(WC)<=set(keys) or len(keys)!=len(set(keys)) or {'net_profit','cfo'} & set(keys)
            or not all(pair_ok(ledger,k) for k in ['cfo','net_profit',*keys])):
        raise ValueError('CONVERSION_BASIS')
    def level(k,s=''):
        return D(facts[k+s]['yuan'])
    for s in ('','_prior'):
        if level('net_profit',s)+sum(level(k,s) for k in keys)!=level('cfo',s):
            raise ValueError('CONVERSION_COLUMNS')
    def terms(group):
        return [[k+s,sign] for k in group for s,sign in [('',1),('_prior',-1)]]
    def claim(name,group):
        claims[name]=dict(expression=terms(group),scale=100000000,decimals=4,signed=True)
    rows=[['上期经营净额','cfo_prior','start'],['合并净利',terms(['net_profit']),'step']]
    rows.extend([label,terms([k]),'step'] for k,label in WC.items())
    rest=[k for k in keys if k not in WC]
    for label,predicate in [('其余调增',lambda x:x>0),('其余调减',lambda x:x<0),('其余持平',lambda x:x==0)]:
        group=[k for k in rest if predicate(level(k)-level(k+'_prior'))]
        if group:
            rows.append([label,terms(group),'step'])
    rows.append(['本期经营净额','cfo','total'])
    claim('conversion_profit',['net_profit'])
    claim('conversion_wc',WC)
    claim('conversion_total',['cfo'])
    detail='合并净利贡献 {{conversion_profit}} 亿元，存货、经营性应收和应付合计贡献 {{conversion_wc}} 亿元。'
    if rest:
        claim('conversion_rest',rest)
        detail+='其余已列调节合计 {{conversion_rest}} 亿元。'
    detail+='经营净额合计变化 {{conversion_total}} 亿元。'
    net=level('cfo')-level('cfo','_prior')
    working=sum(level(k)-level(k,'_prior') for k in WC)
    # A net contribution larger than the total reflects offsets, not a share.
    if 0 < working <= net:
        claims['conversion_share']=dict(expression=terms(WC),denominator=terms(['cfo']),scale=1,multiplier=100,decimals=1)
        detail+='三项营运资金净贡献占变动的 {{conversion_share}}%。'
    return dict(id='effects',family='signed_bridge',nav='经营现金变动',question='利润与营运资金各贡献多少经营现金变动？',
                eyebrow='同比贡献 · 间接法',adaptive_layout='BRIDGE_LABEL_CLEARANCE_V1',rows=rows,analysis=detail)


def segment_changes(ledger,claims):
    from decimal import Decimal as D
    from research_capabilities import pair_ok
    facts=ledger['facts']
    parts=[]
    def proved(keys):
        return all(pair_ok(ledger,k) and all(facts[k+s]['classification']=='DISCLOSED'
                   and facts[k+s].get('source_sha256',ledger['issuer']['filing_sha256'])==ledger['issuer']['filing_sha256']
                   for s in ('','_prior')) for k in keys)
    def closes(keys,total):
        return proved([*keys,total]) and all(sum(D(facts[k+s]['yuan']) for k in keys)==D(facts[total+s]['yuan'])
                                               for s in ('','_prior'))
    def change(name,terms):
        claims[name]=dict(expression=[[k+s,v*sign] for k,v in terms for s,sign in [('',1),('_prior',-1)]],
                          scale=100000000,decimals=4,signed=True)
        return '{{'+name+'}}'
    if closes(['main_rev','other_business_rev'],'rev'):
        def move(k):
            return D(facts[k]['yuan'])-D(facts[k+'_prior']['yuan'])
        parts.append('主营收入同比 '+change('main_move',[('main_rev',1)])+' 亿元，其他业务收入同比 '+
                     change('other_move',[('other_business_rev',1)])+' 亿元。')
        if move('rev')*move('main_rev')<0:
            parts.append('其他业务变动超过合并收入净变动，主营方向与合计相反。')
        if closes(['main_cost','other_business_cost'],'cogs'):
            results=[]
            for key,label in (('main','主营'),('other_business','其他业务')):
                terms=[(key+'_rev',1),(key+'_cost',-1)]
                results.append(move(key+'_rev')-move(key+'_cost'))
                parts.append(label+'毛利同比 '+change(key+'_gross_move',terms)+' 亿元。')
            if results[0]*results[1]<0:
                parts.append('两块业务的毛利贡献方向相反，合计掩盖了抵消。')
    bases=sorted(k[:-4] for k in facts if re.fullmatch('region[0-9]+_rev',k))
    if len(bases)>=2:
        rev=[b+'_rev' for b in bases]
        cost=[b+'_cost' for b in bases]
        for scope,rt,ct in [('合并','rev','cogs'),('主营','main_rev','main_cost')]:
            if not closes(rev,rt):
                continue
            gross=not ledger.get('segment_conflicts') and closes(cost,ct)
            items=[]
            moves=[]
            for b in bases:
                terms=[(b+'_rev',1)]+([(b+'_cost',-1)] if gross else [])
                label=facts[b+'_rev']['source_row_label']
                moves.append((label,sum((D(facts[k]['yuan'])-D(facts[k+'_prior']['yuan']))*s for k,s in terms)))
                items.append(label+' '+change(b+'_move',terms))
            parts.append(scope+('毛利' if gross else '收入')+'分地区同比（亿元）为'+'，'.join(items)+'。')
            net=sum(x for _,x in moves)
            offsetters=[label for label,x in moves if net*x<0]
            if offsetters:
                parts.append('、'.join(offsetters)+'与合计方向相反。')
            if not gross:
                parts.append('分区成本缺少可核的两期对照，不据此拆分毛利变化。')
            break
    if ledger.get('segment_conflicts'):
        parts.append('[quote:region_conflict]。只按闭合表对比收入，不将另一表的比较期成本拼接成毛利。')
    if parts:
        parts.append('销量须按相同单位和并表范围比较，未分离收购影响时不据此推算单价或内生增长。')
    return ''.join(parts)


def compile_article(ledger, brief, story):
    from decimal import Decimal
    import fact_fields
    fact_fields.require(ledger)  # current-schema facts must carry all eight evidence fields
    import v2_builder as vb
    brief = deepcopy(brief)
    lead = story['lead']
    tests = [t for t in supporting_tests(ledger, brief) if t['id'] != lead['mode']]
    brief['theses'].extend(tests)
    issuer = ledger['issuer']
    if story['sha256'] != ledger['source']['original_bytes_sha256'] or story['peers']:
        raise ValueError('FORMAL_SOURCE_SCOPE')
    claims = {}
    from disclosure_drivers import research
    drivers = research(ledger,claims,segment_changes(ledger,claims))
    draft = vb.offline_draft(ledger, vb.rc.assess(ledger))
    def token(m):
        key = m[1]
        value = story['values'][key]
        den = value['denominator']
        claims[key] = dict(expression=value['terms'], denominator=den,
                           scale=1 if den else 100000000, multiplier=100 if den else 1,
                           decimals=2 if den else 4)
        if key=='first_half':
            claims[key]['within_filing']='REVENUE_9M_LESS_DISCLOSED_Q3'
        return '{{'+key+'}}'+('%' if den else '亿元')

    def render(s):
        return re.sub(r'\{(\w+)\}', token, s)

    sections = [[render(t) for t in section] for section in story['sections']]
    answers = [render(q['answer']) for q in brief['question_review'].values()]
    pairs = []
    for field in ('driver','challenger'):
        label, terms = lead['rows'][lead[field]]
        pairs.append([label, [[k+'_prior', sign] for k,sign in terms], terms])
        calc = brief['theses'][0]['calculations'][lead[field]]
        claims[field] = dict(expression=calc['terms'], scale=100000000, decimals=4, signed=True)
    focus = dict(id='effects', family='comparison', nav='驱动对照', question=lead['question'],
                 eyebrow='两期同口径 · 按对结果的贡献方向列示', pairs=pairs, common_scale=True,
                 periods=[issuer['comparative_period'], story['period']], takeaway=lead['answer'],
                 analysis=pairs[0][0]+'同比贡献 {{driver}} 亿元，'+pairs[1][0]+'同比贡献 {{challenger}} 亿元。',
                 counter=lead['rival'], trend=lead['limit'])
    brief['editorial_selection']['lead_exhibit'].update(
        alternative='只列本期构成',tradeoff='两期共轴显示两项水平，旁列有符号差额，区分高基数和当期贡献。')
    if lead['mode']=='conversion':
        issuer['cash_driver_contract']='INDIRECT_CONTRIBUTIONS_V1'
        focus=cash_conversion(ledger,claims)
        focus.update(takeaway=lead['answer'],counter=lead['limit'],
                     trend='下期按原口径剔除本期主因，若合计转向或另一项追平、超过它，重新判断主因。')
        brief['editorial_selection']['lead_exhibit']['tradeoff']='零起点逐项核对经营净额变动，另保留本期净利至现金的调节表。'
    if lead['mode']=='tax':
        focus=dict(id='effects',family='signed_bridge',nav='合并净利',question='税前变动和所得税如何影响合并净利润？',
                   eyebrow='同比贡献 · 合并口径',adaptive_layout='BRIDGE_LABEL_CLEARANCE_V1',
                   rows=[['上期净利','net_profit_prior','start'],['税前变动',[['pretax',1],['pretax_prior',-1]],'step'],
                         ['税费影响',[['income_tax_prior',1],['income_tax',-1]],'step'],['本期净利','net_profit','total']],
                   takeaway=lead['answer'],analysis='税前利润变动 [d:pretax] 亿元，合并净利润变动 [d:net_profit] 亿元。',
                   counter=lead['limit'],trend='下期若税费贡献转向、被其他同向贡献超过或与其并列，不再认定税项单独主导。')
        brief['editorial_selection']['lead_exhibit']['tradeoff']='用零起点显示税前变化和税费影响，保留两期净利核对。'
    if lead['mode']=='reinvestment' and 'cfo_ex_fin' in ledger['facts']:
        from signed_panel import cash_effects
        focus.update(cash_effects(ledger))
        issuer['cash_driver_contract']='TWO_BASIS_CHANGE_V1'
        focus.pop('pairs')
        focus.pop('periods')
        focus.pop('common_scale')
        claims['legal_delta']=dict(expression=[['cfo',1],['cfo_prior',-1]],scale=100000000,decimals=4,signed=True)
        focus['analysis']='法定经营贡献 {{legal_delta}} 亿元。'+focus['analysis']
        brief['editorial_selection']['lead_exhibit']['tradeoff']='共用零轴比较两种经营贡献，按剔除口径逐项核对余量变动。'
    for q in brief['question_review'].values():
        q['answer'] = render(q['answer'])
    panels = {p['kind']:p for p in story['panels']}
    choices = [('profit-formation',2,'cost'),('disclosed-business-economics',0,'split'),
               ('margin-transmission',1,'margin'),('gross-profit-change',2,'split'),
               ('profit-quality',3,'quality'),('cash-formation',4,'realization'),
               ('operating-cash-direct',4,'direct'),('working-capital',4,'working'),
               ('cash-reinvestment',5,'cover'),('balance-structure',6,'debt'),('cash-close',6,'cash')]
    candidates = {f['id']:f for f in draft['figure_candidates']}
    takeaways = {
        'profit-formation': '合并收入{rev}，经成本、费用与税项后归母净利润{parent_net}。',
        'margin-transmission': '毛利率 [r:gm]%，较上期 [p:gm] 个百分点。',
        'gross-profit-change': '收入变动{d_rev}，成本变动{d_cogs}，毛利净变动{d_gp}。',
        'profit-quality': '归母和扣非本期相差{exception}，扣非同比变动{d_adjusted_parent}。',
        'cash-formation': '合并净利{net_profit}，经营现金{cfo}。',
        'operating-cash-direct': '销售收现{sales_cash}，购货及接受劳务付现{purchase_cash}。',
        'working-capital': '应收账款余额变动{d_ar}，存货余额变动{d_inventory}。',
        'cash-reinvestment': '购建付现{cash_capex}，经营现金扣购建后为{surplus}。',
        'balance-structure': '负债占资产{debt_pct}，负债合计{liabilities}。',
        'cash-close': '现金及等价物从{cash_open}变为{cash_close}。',
    }
    if 'group_surplus' in story['values']:
        takeaways['cash-reinvestment'] = '合并经营现金扣购建为{group_surplus}，剔除合并现金表金融业务行后为{surplus}。'
    figures = []
    roles = {'effects':'secondary'}
    for key, i, kind in choices:
        if lead['mode']=='gross' and key=='operating-cash-direct' and 'cash-formation' in candidates:
            continue  # retain a cash bridge and the distinct signed gross bridge
        if key not in candidates:
            continue
        spec = candidates[key]
        panel = panels.get(kind)
        parts = answers[i].split('。')
        caption = takeaways.get(key, parts[0]+'。')
        if key not in takeaways or not set(re.findall(r'\{(\w+)\}',caption)) <= story['values'].keys():
            caption = parts[0]+'。'
        else:
            caption = render(caption)
        fig = dict(id=key, from_candidate=key, question=spec['question'],
                   takeaway=caption,analysis='。'.join(parts[1:]) or answers[i],
                   counter=panel['rival'] if panel else lead['limit'],
                   trend=panel['test'] if panel else answers[7])
        if key == 'profit-formation' and 'nci_prior' in ledger['facts'] and 'nci' in ledger['facts']:
            from comparison_basis import require_pair
            require_pair(ledger,'nci','nci_prior')
            claims['minority_delta'] = dict(expression=[['nci',1],['nci_prior',-1]],scale=100000000,decimals=5,signed=True)
            fig['analysis'] += '合并净利变动减去少数股东损益变动 {{minority_delta}} 亿元，归母变动为 '+render('{d_parent_net}')+'。'
        if key == 'cash-close':
            fig['analysis'] = '法定经营现金 [y:cfo] 亿元、投资现金 [y:cfi] 亿元和筹资现金 [y:cff] 亿元共同影响余额。核对期末数还需计入汇率影响。'
        if key == 'cash-formation':
            fig['analysis']='以合并净利润为起点，逐项加回或扣除补充资料中的调节额，得到本期经营净额。两者相差 {{cash_gap}} 亿元。' if 'cash_gap' in claims else '以合并净利润为起点，逐项核对非现金损益和经营性往来，得到本期经营净额。'
        if key == 'operating-cash-direct':
            fig.update(analysis='两项收付之差还需计入人工、税费及其他经营收付，才能核对经营净额 [y:cfo] 亿元。',
                       counter='销售收现可能来自前期应收或客户预付，采购付现也受结算时点影响，不能据此认定当期毛利变化。',
                       trend='下期对照销售收现与收入、采购付现与成本的变动，若方向背离，再查回款与付款周期。')
        if key == 'disclosed-business-economics' and drivers['segments']:
            fig.update(analysis=drivers['segments'],counter='主营与其他业务按业务口径划分，地区按销售范围划分，不能跨维度相加。',
                       trend='下期复核各地区同口径增量，若抵消关系改变，重新判断增长来源。')
        if key == 'margin-transmission':
            fig['question']='每百元收入能留下多少毛利？'
            fig['analysis'] = '每百元收入留下 [r:gm] 元毛利。销售结构、售价与单位成本均会改变这一比例，不能仅凭毛利率判断单品提价。'
        if key == 'gross-profit-change':
            fig.update(gross_caption(ledger))
            if lead['mode']=='tax' and min(Decimal(ledger['facts'][k]['yuan']) for k in ('rev','rev_prior'))>0:
                fig['analysis']+='毛利率 [r:gm]%，同比 [p:gm] 个百分点。[quote:gross_split]。规模效应含价格和结构变化。'
        if key == 'cash-reinvestment' and 'cfo_ex_fin' in ledger['facts']:
            fig['question']='两种口径下，购建后各余多少现金？'
            from delivery_research import adjusted_cash_terms
            terms = adjusted_cash_terms(ledger)
            if not terms:
                raise ValueError('CASH_BASIS_UNPROVEN')
            for ident, operands in [('group_cash', [['cfo',1]]), ('core_cash', terms),
                                    ('finance_gap', [[k,-s] for k,s in terms if k!='cfo'])]:
                level = operands + ([] if ident=='finance_gap' else [['cash_capex',-1]])
                previous = [[k+'_prior',s] for k,s in level]
                for suffix, expr in [('_now',level),('_old',previous),('_change',level+[[k,-s] for k,s in previous])]:
                    claims[ident+suffix] = dict(expression=expr,scale=100000000,decimals=4,signed=True)
            fig['analysis'] = ('扣除购建付现后，法定合并口径由 {{group_cash_old}} 亿元变为 {{group_cash_now}} 亿元，'
                               '变动 {{group_cash_change}} 亿元。剔除合并现金表金融业务行后，由 {{core_cash_old}} 亿元变为 '
                               '{{core_cash_now}} 亿元，变动 {{core_cash_change}} 亿元。两口径变动之差 {{finance_gap_change}} '
                               '亿元来自金融业务现金收付，不计作主营回款改善。下期若少付购建的贡献消失，再看剔除后的经营收现能否补足缺口。')
        if spec['family']=='signed_bridge':
            fig.update(adaptive_layout='BRIDGE_LABEL_CLEARANCE_V1')
        if spec['family']=='stock_delta':
            fig.update(adaptive_layout='STOCK_SEPARATE_LANES_V1', **stock_copy(spec, claims))
        roles[key] = ('primary' if key=='profit-formation' else 'secondary' if key in
                      ('disclosed-business-economics','margin-transmission','cash-formation',
                       'balance-structure','cash-reinvestment') else 'reference')
        figures.append(fig)
    if lead['mode']=='gross':
        focus['question']='两期收入和成本的规模如何变化？'
        focus['analysis'] += '按同一收入、成本口径对照，营业收入减营业成本得到营业毛利。'
        if 'split' in panels:
            focus['trend'] = '[quote:gross_split]。规模效应含售价、销量及组合，不能当成纯销量。'
    if focus['family']=='signed_bridge' and 'cash-formation' in roles:
        roles['cash-formation']='reference'
    figures.insert(1, focus)
    for f in reversed(drivers['figures']):
        roles[f['id']]='secondary'
        figures.insert(2,f)
    draft.update(order=[f['id'] for f in figures], new_figures=figures, roles=roles,
                 glance=[s[1].split('。')[0]+'。' for s in sections])
    essays = [dict(id='section-'+str(i),eyebrow='合并报表',title=s[0],paragraphs=s[1:])
              for i,s in enumerate(sections)]
    detail=list(drivers['structure'])
    if drivers['segments'] and 'disclosed-business-economics' not in candidates:
        detail.insert(0,drivers['segments'])
    if detail:
        essays.append(dict(id='business-drivers',eyebrow='合并附注',title='哪些业务在抵消，哪些结构只能看本期？',
                           paragraphs=detail+['各维度单独核对，不能相加。下期用同一并表范围复核各项贡献方向。']))
    if drivers['expense']:
        essays.append(dict(id='selling-detail',eyebrow='经营反证',title='销售费用的变化来自哪里？',
                           paragraphs=drivers['expense']))
    essays.append(dict(id='challenge',eyebrow='下一期验证',title='替代解释与下一期检验',
                       paragraphs=['替代解释。'+lead['rival'],answers[7]]))
    for t in tests:
        calc = t['calculations'][0]
        name = 'test_'+t['id']
        claims[name] = dict(expression=calc['terms'], scale=100000000, decimals=4, signed=True)
        test = t['next_disclosure_test']
        essays.append(dict(id='test-'+t['id'], eyebrow='可比口径', title=t['question'],
            paragraphs=[test['metric']+' {{'+name+'}} 亿元。'+t['strongest_alternative'],
                        test['falsifies_when']]))
    notes = [dict(theme=p['question'],pages=p['pages'],finding=p['rival'],boundary=p['test'])
             for p in panels.values()]
    draft['article'].update(evidence_spread='SOURCE_BOUND_V1',title=lead['question'], deck=lead['answer'],
        thesis=dict(title=lead['name'],body=focus['analysis']+lead['limit']),
        quantified_claims=claims, essays=essays, notes=notes,
        metrics=[dict(label=ledger['facts'][k]['label'],value='[y:'+k+'] 亿元',
                      context='上期 [y:'+k+'_prior] 亿元') for k in ('rev','parent_net','cfo')],
        accounting_identities=[dict(name='资产负债表',left='assets',right=[['liabilities',1],['equity',1]]),
                               dict(name='税后利润',left='net_profit',right=[['pretax',1],['income_tax',-1]])])
    if ledger.get('segment_conflicts'):
        draft['article'].setdefault('calculations',[]).append('region_conflict')
    if (lead['mode']=='gross' and 'split' in panels) or any('[quote:gross_split]' in f['analysis'] for f in figures):
        draft['article'].setdefault('calculations',[]).append('gross_split')

    return brief,draft


def attach_contract_note(ledger, draft):
    from decimal import Decimal
    import fin_intake as fi
    facts = ledger['facts']
    if not all('contract_liabilities'+s in facts for s in ('','_prior')):
        return
    now,old = (Decimal(facts['contract_liabilities'+s]['yuan']) for s in ('','_prior'))
    if now>=old:
        return
    with fi.pymupdf().open(fi.ROOT/ledger['source']['source_path']) as doc:
        for page,source in enumerate(doc,1):
            text=' '.join(source.get_text().split())
            m=re.search(r'合同负债 单位：元 项目 期末余额 期初余额 递延服务收入 ([0-9,.]+) ([0-9,.]+)',text)
            reason=re.search(r'递延服务收入 (-[0-9,.]+) 主要包括.{1,105}?确认收 *入减少等',text)
            if not m or not reason or tuple(Decimal(x.replace(',','')) for x in (*m.groups(),reason[1]))!=(now,old,now-old):
                continue
            article=draft['article']
            article.setdefault('source_quotes',{}).update(deferred=dict(page=page,text=m.group()),rollforward=dict(page=page,text=reason.group()))
            article['essays'][2]['paragraphs'].append(
                '[quote:deferred]。[quote:rollforward]。预收形成的期末待履约余额下降，期初预收结转可以贡献当期收入却不产生同期回款。'
                '余额净减不能直接当作经营现金流出或订单流失，仍需分别核对新增预收和履约进度。')
            break


def stage(base, ledger, brief, story, *, author_plan=None):
    revised, draft = compose(ledger, brief, story)
    if any(t.get('basis')=='disclosure' for t in ledger.get('source_review',{}).get('tables',[])):
        draft['article']['publication_navigation']='CATALOG_RETURN_V1'
    return stage_draft(base,ledger,revised,draft,author_plan=author_plan)


def compose(ledger, brief, story):
    if (story['issuer'], story['period']) != (ledger['issuer']['code'],ledger['issuer']['fiscal_period']):
        raise ValueError('FORMAL_ISSUER_PERIOD_MISMATCH')
    ledger['issuer']['flow_display']='RAW_YI_V1'
    revised,draft=compile_article(ledger,brief,story)
    if story['lead']['mode']=='gross':
        gross_evidence(ledger,draft)
    import fin_intake as fi
    from disclosure_drivers import vertical_volumes
    with fi.pymupdf().open(fi.ROOT/ledger['source']['source_path']) as doc:
        if story['lead']['mode']=='conversion':
            conversion_volumes(doc,ledger,draft['article'])
        vertical_volumes(doc,draft['article'],ledger['issuer'],ledger)
    attach_contract_note(ledger,draft)
    from material_notes import profit_notes
    from decimal import Decimal
    evidence=set()
    notes,tax = profit_notes(ledger,evidence=evidence)
    if notes:
        article = draft['article']
        article.setdefault('calculations', []).append('profit_notes')
        # Reserve a counterfactual chart for evidence that actually changes the sign.
        from economic_evidence import delta
        if 'credit_impairment' in evidence:
            change=delta(ledger,'operating_profit')
            effect=delta(ledger,'credit_impairment')
            if change*(change-effect)<0:
                pair=[['operating_profit',1],['credit_impairment',-1]]
                prior=[[k+'_prior',sign] for k,sign in pair]
                ident='operating-credit-test'
                sensitivity=dict(id=ident,nav='减值反证',family='comparison',common_scale=True,
                    periods=[ledger['issuer'][k] for k in ('comparative_period','fiscal_period')],
                    pairs=[['营业利润','operating_profit_prior','operating_profit'],
                           ['扣除减值影响',prior,pair]],
                    eyebrow='合并口径 · 单因素测算',question='信用减值损益不变，营业利润还会同向变化吗？',
                    takeaway='固定减值后，营业利润同比'+('由增转降。' if change>0 else '由降转增。'),
                    analysis='两期营业利润各减去当期有符号的信用减值损益。两列的差额等于将减值固定在上期时的利润变动。',
                    counter='该测算仅隔离会计影响，不代表没有信用风险，也不等同实际收款。',
                    trend='下期对照应收账款账龄和转回金额，检查利润变化是否仍由减值驱动。')
                draft['new_figures'].insert(2,sensitivity)
                draft['roles'][ident]='secondary'
                draft['order'].insert(2,ident)
        article['essays'].append(dict(id='tax-notes', eyebrow='合并附注',title='哪些损益变动需要单独核对？',
            paragraphs=[f'[quote:profit_note_{i}]' for i in range(len(notes))]))
    article=draft['article']
    claims=article['quantified_claims']
    if story['lead']['mode']=='tax':
        net=Decimal(ledger['facts']['net_profit']['yuan'])-Decimal(ledger['facts']['net_profit_prior']['yuan'])
        article['title']='合并净利润为何'+('上升' if net>0 else '下降')+'？'
        article['metrics']=[]
        for label,k in [('税前利润','pretax'),('所得税费用','income_tax'),('合并净利润','net_profit')]:
            claims['movement_'+k]=dict(expression=[[k,1],[k+'_prior',-1]],scale=10000,decimals=2,signed=True,grouping=True)
            article['metrics'].append(dict(label=label,value='[y:'+k+'] 亿元',context='同比 {{movement_'+k+'}} 万元'))
        article['deck']='税前利润同比 {{movement_pretax}} 万元。'+('[quote:tax_driver]' if tax else '所得税费用变动 {{movement_income_tax}} 万元。')+'合并净利因此同比 {{movement_net_profit}} 万元。'
        article['thesis']=dict(title='合并与归母',body='合并净利同比 {{movement_net_profit}} 万元，归母净利同比 [d:parent_net] 亿元。两者差异需核对少数股东损益。')
        draft['glance']=['收入 [y:rev] 亿元，毛利率 [r:gm]%，同比 [p:gm] 个百分点。' if 'cogs_prior' in ledger['facts'] and 'cogs' in ledger['facts'] else '收入 [y:rev] 亿元。',
                         '归母净利 [y:parent_net] 亿元，归属口径与合并净利分开。','经营净额 [y:cfo] 亿元，递延税项不等于当期收现。']
        if tax:
            ledger['issuer']['tax_note_contract']='PAIRED_EXPENSE_V1'
            focus = next(f for f in draft['new_figures'] if f['id']=='effects')
            focus['display_unit']='万元'
            focus['rows'][2][0]='现税与递延合计'
        draft['new_figures'][1]['analysis']=article['deck']
    if ledger['issuer'].get('cash_driver_contract')=='TWO_BASIS_CHANGE_V1':
        article['metrics']=[]
        for key,label in [('legal_delta','法定经营贡献'),('core_cash_change','剔除后余量变化'),('cash_capex','购建贡献')]:
            if key=='cash_capex':
                expr=[['cash_capex_prior',1],['cash_capex',-1]]
            elif key=='core_cash_change':
                label='剔除后经营贡献'
                expr=[[k,s] for k,s in claims[key]['expression'] if k.removesuffix('_prior')!='cash_capex']
            else:
                expr=claims[key]['expression']
            claims['summary_'+key]=dict(expression=expr,scale=100000000,decimals=2,signed=True)
            article['metrics'].append(dict(label=label,value='{{summary_'+key+'}} 亿元',context='同比变动'))
        draft['glance']=['收入 [y:rev] 亿元，归母净利 [y:parent_net] 亿元。',
                         '法定经营净额 [y:cfo] 亿元，剔除金融行后 [y:cfo_ex_fin] 亿元。',
                         '购建付款 [y:cash_capex] 亿元，两种口径各扣一次。']
    from acquisition_evidence import attach
    attach(ledger,draft)
    from profit_drivers import attach as attach_profit
    with fi.pymupdf().open(fi.ROOT/ledger['source']['source_path']) as doc:
        attach_profit(ledger,draft,doc)
    return revised,draft


def stage_draft(base, ledger, revised, draft, *, author_plan=None):
    if author_plan is not None:
        from author_research import apply
        apply(base,ledger,revised,draft,author_plan)
    out = render_draft(base, ledger, revised, draft)
    capture(out)
    print('FORMAL_CANDIDATE_PENDING_REVIEW',out)
    return out


def render_draft(base, ledger, revised, draft):
    """Build the article independently of screenshot capture and review."""
    import v2_builder as vb
    from source_publication import publish
    code, period = ledger['issuer']['code'],ledger['issuer']['fiscal_period']
    root = base/'formal'
    out = root/code/period
    out.mkdir(parents=True,exist_ok=False)
    for name,data in [('source-ledger',ledger),('research-brief',revised),
                      ('publication',{}),('v2-draft',draft)]:
        write(out/(name+'.json'),data)
    old = os.environ.get('FINANCIALS_DOSSIER_ROOT')
    try:
        os.environ['FINANCIALS_DOSSIER_ROOT'] = str(root.resolve())
        vb.cmd_apply(SimpleNamespace(code=code,period=period))
        import json
        from source_publication import expand_claims, validate_figure_copy
        expanded = expand_claims(json.loads((out/'publication.json').read_text()), ledger)
        validate_figure_copy(expanded)
        check_exhibit_value(expanded['figures'])
        publish(out,out/'report.html')
    finally:
        if old is None:
            os.environ.pop('FINANCIALS_DOSSIER_ROOT',None)
        else:
            os.environ['FINANCIALS_DOSSIER_ROOT'] = old
    return out


def capture(out):
    """Attach browser observations only. Never mark editorial review complete."""
    import hashlib
    import json
    import subprocess
    import sys
    import fin_intake as fi
    html = out/'report.html'
    digest = hashlib.sha256(html.read_bytes()).hexdigest()
    evidence = {'current_html_sha256': digest}
    views = []
    review = out/'editorial-self-review.json'
    if review.exists():
        raise ValueError('FORMAL_REVIEW_ALREADY_EXISTS')
    for engine, widths in [('chromium',[1440,768,390]),('webkit',[375])]:
        directory = out/'visual-qa'/engine
        subprocess.run([sys.executable, str(fi.ROOT/'scripts/qa_offline_candidate.py'),
                        str(html), '--engine', engine, '--out', str(directory)], check=True)
        path = directory/'browser.json'
        receipt = json.loads(path.read_text())
        if (receipt['sha256'] != digest or receipt['browser'] != engine or
                sorted(v['width'] for v in receipt['viewports']) != sorted(widths)):
            raise ValueError('FORMAL_BROWSER_RECEIPT_DRIFT')
        evidence[engine+'_receipt'] = str(path.relative_to(out))
        views.extend(dict(browser=engine,width=w) for w in widths)
    if hashlib.sha256(html.read_bytes()).hexdigest() != digest:
        raise ValueError('FORMAL_HTML_CHANGED_DURING_CAPTURE')
    write(review, dict(status='NOT_CHECKED', independent_human_review='NOT_CHECKED',
                       browser_evidence=evidence, required_viewports=views))


def conversion_volumes(doc, ledger, article):
    """Preserve unit-bearing production-table rows, never divide consolidated sales by them."""
    from material_notes import extract, by_kind
    groups = {}
    for record in by_kind(extract(doc, ledger), 'volume'):
        page = record['page']
        header = doc[record.get('header_page', page)-1].get_text()
        # Compaction may absorb the start of a note into the first row label.
        if '产销量情况说明' in re.sub(r'\s+', '', doc[page-1].get_text())[:record['end']]:
            continue
        prefix = re.sub(r'\s+', '', header)
        if 'header_page' not in record:
            prefix = prefix[:record['start']]
        table = prefix.rpartition('产销量情况分析表')[2]
        if '生产量销售量库存量' not in table or '产销量情况说明' in table:
            continue
        text = ' '.join(doc[page-1].get_text().split())
        match = re.search(r' *'.join(map(re.escape, record['printed'])), text)
        if not match or len(match.group()) < 12:
            continue
        unit = record['unit'].split('、')[0]
        groups.setdefault(unit, []).append(dict(page=page, text=match.group()))
    if not groups:
        return
    quotes = article.setdefault('source_quotes', {})
    body = article['essays'][0]['paragraphs']
    body.append('产销表前三列数量依次为生产量、销售量和库存量。按原表单位分列，不能跨单位加总销量。')
    for i, (unit, records) in enumerate(groups.items()):
        refs = []
        for j, row in enumerate(records):
            key = f'sales_volume_{i}_{j}'
            quotes[key] = row
            refs.append('[quote:'+key+']')
        body.append('按'+unit+'计。'+'。'.join(refs)+'。')
    body.append('收购可能改变并表期间和产品组合。未核实同范围销量前，不由合并收入倒推单价或内生增速。')


def gross_evidence(ledger,draft):
    import fin_intake as fi
    from material_notes import extract, by_kind
    article=draft['article']
    quotes=article.setdefault('source_quotes',{})
    body=article['essays'][0]['paragraphs']
    with fi.pymupdf().open(fi.ROOT/ledger['source']['source_path']) as doc:
        notes=extract(doc,ledger)
        for kind,explanation in [
            ('product','该行仅说明披露分类的收入与成本。缺双期完整勾稽，不能用单品替代全集团。'),
            ('volume','依次为生产量、销售量、库存量及各自同比。销量变化不等同收入变化，仍须对照售价及品类组合。')]:
            for i,record in enumerate(by_kind(notes,kind)[:3]):
                text=' '.join(doc[record['page']-1].get_text().split())
                match=re.search(r' *'.join(map(re.escape,record['printed'])),text)
                if match and len(match.group())>=12:
                    name=kind+'_'+str(i)
                    quotes[name]=dict(page=record['page'],text=match.group())
                    body.append('[quote:'+name+']。'+explanation)
        for page,source in enumerate(doc,1):
            text=' '.join(source.get_text().split())
            gross_rows(text,page,quotes,body)
            match=re.search(r'财务费用(?:变动原因说明)?[：:][^。]{0,90}汇兑[^。]{1,80}。',text)
            if match and len(match.group())>=12 and 'exchange' not in quotes:
                quotes['exchange']=dict(page=page,text=match.group())
                body.append('公司解释为[quote:exchange]汇兑损益影响财务费用，不等于产品毛利或现金流量表汇率影响。')


def gross_rows(text, page, quotes, body):
    """Retain verbatim unit-bearing rows and the population boundary."""
    def add(key, match, explanation):
        if match and key not in quotes and len(match.group()) >= 12:
            quotes[key] = dict(page=page, text=match.group())
            body.append('[quote:'+key+']。'+explanation)
    num = r'[-−(（]?[\d,]+(?:\.\d+)?[)）]?'
    if '万台' in text and re.search(r'生产量|销售量|销量|库存量',text):
        for name,label in [('sales','销'),('output','生产'),('inventory','库存')]:
            pattern = label + (r'售?' if name=='sales' else '') + r'量\s*[(（]?万台[)）]?\s*' + num + r'\s+' + num
            match = re.search(pattern,text)
            if not match and re.search(r'单位[：:]?\s*万台',text):
                match = re.search(label + (r'售?' if name=='sales' else '') + r'量\s+' + num + r'\s+' + num,text)
            add('volume_'+name,match,'按表列顺序核对万台数量，不能用合并收入除以该数量推算单价。')
    add('exchange_row',re.search(r'汇兑损益\s+'+num+r'\s+'+num,text),
        '该行列示两期汇兑损益，不能将汇率影响当作产品毛利。')
    if re.search('自产|自主生产',text) and ('外采' in text or '外购' in text) and re.search('产量|销量|产销|销售量',text):
        add('volume_scope',re.search(r'[^\d。；]{0,35}(?:自产|自主生产)[^。；]{0,70}(?:外采|外购)[^。；]{0,35}',text),
            '产销口径受原表范围限制，不能把自产销量作为全部销售收入的分母。')

def gross_caption(ledger):
    """Read both signed steps before formatting, including sub-display changes."""
    from decimal import Decimal
    def delta(key):
        return Decimal(ledger['facts'][key]['yuan'])-Decimal(ledger['facts'][key+'_prior']['yuan'])
    rev, cost = delta('rev'), delta('cogs')
    def direction(v):
        return '增加' if v>0 else '减少' if v<0 else '持平'
    def effect(v):
        return '推高毛利' if v>0 else '压低毛利' if v<0 else '对毛利无增减'
    return dict(takeaway=f'收入{direction(rev)}，成本{direction(cost)}，毛利{direction(rev-cost)}。毛利净变动 {{{{d_gp}}}} 亿元。',
                analysis=f'同比变动从零起算。收入{direction(rev)}，{effect(rev)}。成本{direction(cost)}，{effect(-cost)}。合计按未舍入金额计算。')
