"""Attribution is arithmetic over pinned report revisions. No model-generated numbers."""
import json
from datetime import date
from decimal import Decimal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.database import connect
from app.deepseek import DeepSeekProvider, provider_http_client
from app.model_config import tenant_model_scope
from app.team_reports import totals

ACTIONS = {
    'coverage':'先核对缺报日期和组报版本，补齐后再比较，避免把上报范围变化误判为业绩波动。',
    'scope':'有小组或人员只在一个期间有记录，请核对调组、入职及上报范围。',
    'calls':'核对有效通话量、排班天数和名单分配，确认触达量变化的来源。',
    'conversion':'按名单渠道复核成交单数与通话次数，并抽查两期成交口径。',
    'ticket':'对照两期订单结构和折扣记录，核实平均每单成交额的变化。',
    'paid':'对照回款日期和账期，检查是否存在跨期到账或未核销款项。',
    'loss':'按同一物料规格核对投入量、报损单和返工记录，确认损耗率变化。',
    'stock':'核对期末库位覆盖和出入库记录，排除盘点时间差。',
    'pending':'核对仓运任务到期时间和积压记录，确认未完成任务变化。',
    'baseline':'基期或本期缺少可比数据，先核对正式上报范围。',
    'monitor':'保留本期口径，下一周期复核变化是否持续。',
}
CENT = Decimal('0.01')


def number(value):
    return None if value is None else format(value,'f')


def ratio(a,b):
    return Decimal(a)/Decimal(b) if a is not None and b is not None and Decimal(b) else None


def sales_metrics(period):
    rows=period['totals']['sales']
    if not rows:
        return None
    values=rows[0]['values']
    return {**values,'conversion':number(ratio(values['orders'],values['calls'])),
            'ticket':number(ratio(values['amount'],values['orders']))}


def breakdown(current,previous):
    if not current or not previous:
        return None
    if any(v[k] is None for v in (current,previous) for k in ('conversion','ticket')):
        return None
    a,b=({k:Decimal(v) for k,v in data.items()} for data in (current,previous))
    # Sequential substitution: calls, orders/calls, amount/orders. Last component absorbs cent rounding.
    delta=a['amount']-b['amount']
    calls=((a['calls']-b['calls'])*b['conversion']*b['ticket']).quantize(CENT)
    conversion=(a['calls']*(a['conversion']-b['conversion'])*b['ticket']).quantize(CENT)
    return dict(delta=number(delta),calls=number(calls),conversion=number(conversion),
                ticket=number(delta-calls-conversion))


def collect(db,tenant,period):
    measures={}
    end=date.fromisoformat(period['end'])
    for g in period['groups']:
        people={}
        for source in g['sources']:
            release=db.execute("""SELECT payload FROM daily_releases
                WHERE tenant=? AND team=? AND day=? AND rev=?""",
                (tenant,g['id'],source['day'],source['rev'])).fetchone()
            if not release:
                raise HTTPException(409,'历史组报版本缺失，无法核对个人贡献')
            for row in json.loads(release[0]):
                if row['state']=='sent':
                    people.setdefault(row['uid'],[]).append((date.fromisoformat(source['day']),row))
        def add(uid,name,buckets):
            for bucket in buckets:
                key=(g['kind'],g['id'],uid,tuple(bucket.get('dimensions',[])))
                measures[key]=dict(team=g['name'],name=name,label=bucket['label'],values=bucket['values'])
        add(None,None,g['totals'])
        for uid,entries in people.items():
            add(uid,entries[-1][1].get('name') or '员工',totals(g['kind'],entries,end))
    return measures


def contributions(current,previous):
    rows=[]
    for key in sorted(current.keys()|previous.keys(),key=lambda k:(k[0],k[1],k[2] or '',k[3])):
        a,b=current.get(key),previous.get(key)
        source=a or b
        values={}
        for metric in source['values']:
            left=a['values'].get(metric) if a else None
            right=b['values'].get(metric) if b else None
            delta=None
            if left is not None and right is not None:
                delta=Decimal(left)-Decimal(right)
            elif metric not in ('rate','stock'):
                # Contribution to the observed total only. Missing observations stay null in both displayed columns.
                delta=Decimal(left or '0')-Decimal(right or '0')
            values[metric]=dict(current=left,previous=right,delta=number(delta))
        rows.append(dict(kind=key[0],team=source['team'],name=source['name'],label=source['label'],
                         scope='both' if a and b else 'current' if a else 'previous',values=values))
    return rows


def analyze(root,tenant,report):
    if report['kind'] not in ('weekly','monthly'):
        raise HTTPException(422,'日报仅展示事实，归因用于周报和月报')
    current,previous=report['current'],report['previous']
    with connect(root) as db:
        db.execute('BEGIN')
        details=contributions(collect(db,tenant,current),collect(db,tenant,previous))
    sales,old=sales_metrics(current),sales_metrics(previous)
    bridge=breakdown(sales,old)
    gaps=[p['expected']-p['submitted'] for p in (current,previous)]
    actions=[]
    if any(gaps):
        actions.append('coverage')
    if any(r['scope']!='both' for r in details):
        actions.append('scope')
    if not details or not any(r['scope']=='both' for r in details):
        actions.append('baseline')
    if sales and old:
        for key in ('calls','conversion','ticket','paid'):
            if sales[key] is not None and old[key] is not None and Decimal(sales[key])<Decimal(old[key]):
                actions.append(key)
    flags=[]
    for metric in report['comparison']:
        field=metric['field']
        pct=metric['previous_pct']
        abnormal=pct is not None and abs(Decimal(pct))>=20
        if field in ('rate','pending') and metric['previous'] is not None and metric['value'] is not None:
            abnormal |= Decimal(metric['value'])>Decimal(metric['previous'])
        if abnormal:
            flags.append(metric)
            action={'rate':'loss','loss':'loss','stock':'stock','pending':'pending'}.get(field)
            if action and action not in actions:
                actions.append(action)
    if not actions:
        actions.append('monitor')
    observations=[]
    if bridge:
        labels={'calls':'通话量','conversion':'每通成交单数','ticket':'平均每单成交额'}
        main=max(labels,key=lambda k:abs(Decimal(bridge[k])))
        effect=Decimal(bridge[main])
        if effect:
            observations.append(f"成交金额较前期变化 {Decimal(bridge['delta']):+.2f} 元。按固定顺序分解，绝对影响最大的是{labels[main]}，贡献 {effect:+.2f} 元。")
    if sales and old:
        comparable=[r for r in details if r['kind']=='sales' and not r['name'] and r['scope']=='both']
        if comparable:
            top=max(comparable,key=lambda r:abs(Decimal(r['values']['amount']['delta'])))
            delta=Decimal(top['values']['amount']['delta'])
            if delta:
                observations.append(f"两期均有数据的小组中，{top['team']} 的成交金额变动幅度最大，增减额为 {delta:+.2f} 元。")
    for metric in flags:
        if metric['field']=='rate':
            diff=Decimal(metric['value'])-Decimal(metric['previous'])
            observations.append(f"{metric['label']} 综合损耗率变化 {diff:+.2f} 个百分点。请核对投入与损耗记录。")

    return dict(source='local',observations=observations,sales=sales,prior_sales=old,breakdown=bridge,gaps=gaps,flags=flags,
                contributions=details,actions=[dict(id=k,text=ACTIONS[k]) for k in actions])


class Priorities(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    priorities:list[str]=Field(min_length=1,max_length=3)


def choose(facts):
    provider=DeepSeekProvider.from_env()
    payload=dict(model=provider.model,response_format={'type':'json_object'},max_tokens=200,
                 messages=[dict(role='system',content='按照汇总数据选择最需核查的事项，按重要性返回 JSON 对象，唯一字段 priorities 为一到三个不同的候选键。不得生成数字或原因。'),
                           dict(role='user',content=json.dumps(facts,ensure_ascii=False))])
    with provider_http_client(timeout=25) as client:
        response=client.post('https://api.deepseek.com/chat/completions',
                             headers={'Authorization':'Bearer '+provider.api_key},json=payload)
        response.raise_for_status()
        text=response.json()['choices'][0]['message']['content']
    if not isinstance(text,str) or len(text)>2000:
        raise ValueError('invalid response')
    return Priorities.model_validate_json(text).priorities


def prioritize_actions(root,tenant,result):
    candidates={a['id']:a['text'] for a in result['actions']}
    if len(candidates)<2:
        return dict(result,source='single')
    safe={k:result[k] for k in ('sales','prior_sales','breakdown','gaps')}
    safe['alerts']=[{k:r[k] for k in ('kind','field','value','previous','previous_pct')}
                    for r in result['flags'][:30]]
    safe['candidates']=candidates
    try:
        with tenant_model_scope(root,tenant):
            keys=choose(safe)
        if not keys or len(set(keys))!=len(keys) or not set(keys)<=candidates.keys():
            raise ValueError('unsupported priority')
    except Exception:
        return dict(result,source='fallback')
    return dict(result,source='deepseek',actions=[dict(id=k,text=candidates[k]) for k in keys])
