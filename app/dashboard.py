import json
from typing import Literal

from fastapi import Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.database import connect
from app.daily import FIELDS

Profile = Literal['sales', 'production', 'daily_sales', 'daily_line', 'daily_store']


def layout_key(dataset, profile):
    # The separator cannot occur in a user supplied dataset name.
    return f'{profile}:{dataset}' if profile.startswith('daily_') else dataset



class Card(BaseModel):
    metric: Literal['received_amount', 'order_amount', 'records', 'employees', 'committed_batches',
                    'avg_loss_rate', 'materials', 'departments', 'manufacturers', 'rate_observations',
                    'inbound_quantity', 'outbound_quantity', 'loss_quantity',
                    'calls', 'orders', 'amount', 'paid', 'output', 'inputs', 'loss', 'rate',
                    'done', 'pending', 'stock']
    width: Literal[1, 2] = 1
    title: str = Field(min_length=1, max_length=30)


class Layout(BaseModel):
    dataset: str = Field(default='default', pattern=r'^[\w\-]{1,60}$')
    profile: Profile | None = None
    version: int = Field(ge=0)
    cards: list[Card] = Field(min_length=1, max_length=6)


DEFAULT = [{'metric': key, 'title': title} for key, title in [
    ('received_amount','实收金额'), ('order_amount','成交金额'), ('records','记录数'),
    ('employees','员工数'), ('committed_batches','有效批次')]]

PRODUCTION = [{'metric': key, 'title': title} for key, title in [
    ('avg_loss_rate','平均单据损耗率'), ('records','生产单据'), ('materials','物料种类'),
    ('departments','生产部门'), ('manufacturers','生产厂家'), ('rate_observations','有效损耗率单据')]]


def catalog(profile):
    if profile.startswith('daily_'):
        fields = dict(FIELDS[profile[6:]])
        if profile == 'daily_line':
            fields['rate'] = '综合损耗率'
        return [{'metric': k, 'title': v} for k, v in fields.items()]
    if profile == 'production':
        return PRODUCTION + [{'metric': k, 'title': v} for k, v in (
            ('inbound_quantity', '入库量'), ('outbound_quantity', '出库量'), ('loss_quantity', '损耗量'))]
    return DEFAULT


def read_layout(db, tenant, dataset, profile):
    row = db.execute('SELECT * FROM dashboard_layouts WHERE tenant_id=? AND dataset=?', (tenant, layout_key(dataset, profile))).fetchone()
    options = catalog(profile)
    default = options[:6]
    cards = json.loads(row['layout']) if row else default
    allowed = {card['metric'] for card in options}
    if any(card['metric'] not in allowed for card in cards):
        cards = default
    return {'dataset': dataset, 'version': row['version'] if row else 0,
            'cards': cards, 'options': options, 'profile': profile}

class Chart(BaseModel):
    name: str = Field(min_length=1, max_length=400)
    kind: Literal['auto','line','bar','pie']
    width: Literal[1,2,3]
    height: Literal[220,320,420]


class Grid(BaseModel):
    dataset: str = Field(pattern=r'^[\w-]{1,60}$')
    scope: str = Field(pattern=r'^(sales|production|purchase|generic|industry|team|extra-[0-9a-f]{64})$')
    version: int = Field(ge=0)
    charts: list[Chart] = Field(max_length=100)


def install_dashboard(api, root, member):
    def owner(user):
        if user['role'] != 'owner':
            raise HTTPException(403, '仅老板可设置大屏')

    @api.get('/api/v1/dashboard/layout')
    def get_layout(dataset: str = 'default', profile: Profile = 'sales', user=Depends(member)):
        owner(user)
        if ':' in dataset:
            raise HTTPException(422, '数据集名称无效')
        with connect(root) as db:
            return read_layout(db, user['tenant_id'], dataset, profile)

    @api.put('/api/v1/dashboard/layout')
    def save_layout(body: Layout, user=Depends(member)):
        owner(user)
        if len({card.metric for card in body.cards}) != len(body.cards):
            raise HTTPException(422, '指标不能重复')
        metrics = {card.metric for card in body.cards}
        profiles = [body.profile] if body.profile else ['sales', 'production']
        if not any(metrics <= {c['metric'] for c in catalog(p)} for p in profiles):
            raise HTTPException(422, '指标不属于当前大屏')
        key = layout_key(body.dataset, body.profile or 'sales')
        with connect(root) as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT version FROM dashboard_layouts WHERE tenant_id=? AND dataset=?', (user['tenant_id'], key)).fetchone()
            version = row['version'] if row else 0
            if version != body.version:
                raise HTTPException(409, '布局版本已变化，请重新打开设置')
            db.execute('INSERT INTO dashboard_layouts VALUES(?,?,?,?) ON CONFLICT(tenant_id,dataset) DO UPDATE SET version=excluded.version,layout=excluded.layout',
                       (user['tenant_id'], key, version+1, json.dumps([card.model_dump(exclude_defaults=True) for card in body.cards], ensure_ascii=False)))
        return {'version': version+1, 'cards': [card.model_dump(exclude_defaults=True) for card in body.cards]}


    @api.get('/api/v1/dashboard/charts')
    def get_charts(dataset: str = 'default', user=Depends(member)):
        owner(user)
        with connect(root) as db:
            prefix = 'charts:' + dataset + ':'
            rows = db.execute('SELECT * FROM dashboard_layouts WHERE tenant_id=? AND substr(dataset,1,?)=?',
                              (user['tenant_id'],len(prefix),prefix)).fetchall()
            return {r['dataset'][len(prefix):]: dict(version=r['version'], charts=json.loads(r['layout'])) for r in rows}

    @api.put('/api/v1/dashboard/charts')
    def save_charts(body: Grid, user=Depends(member)):
        owner(user)
        key = 'charts:' + body.dataset + ':' + body.scope
        if len(set(c.name for c in body.charts)) != len(body.charts):
            raise HTTPException(422, '图表名称重复')
        with connect(root) as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT version FROM dashboard_layouts WHERE tenant_id=? AND dataset=?',
                             (user['tenant_id'],key)).fetchone()
            if body.version != (row[0] if row else 0):
                raise HTTPException(409, '图表已由其他窗口修改，请刷新后再编辑')
            db.execute('INSERT INTO dashboard_layouts VALUES(?,?,?,?) ON CONFLICT(tenant_id,dataset) DO UPDATE SET version=excluded.version,layout=excluded.layout',
                       (user['tenant_id'],key,body.version+1,json.dumps([c.model_dump() for c in body.charts])))
        return dict(version=body.version+1,charts=body.charts)


    @api.get('/api/v1/dashboard/rows')
    def source_rows(profile: Literal['sales','production','generic','purchase'], dataset: str = 'default',
                    start: str | None = None, end: str | None = None, material: str | None = None,
                    offset: int = Query(0, ge=0), user=Depends(member)):
        from app.analytics import active_batches, matches_profile, business_date, period
        owner(user)
        first, last = period(start,end)
        with connect(root) as db:
            rows = active_batches(db,user['tenant_id'],dataset)
        items = []
        for batch in rows:
            for record in json.loads(batch['records']):
                if not matches_profile(record, profile):
                    continue
                values = record['values']
                day = business_date(values.get('business_date'))
                if (first and (not day or day<first)) or (last and (not day or day>last)):
                    continue
                if profile=='production' and material and values.get('material_name')!=material:
                    continue
                if offset:
                    offset -= 1
                    continue
                if len(items)==50:
                    return dict(items=items, more=True)
                allowed = ('business_date','employee_name','material_name','received_amount','order_amount',
                           'purchase_amount','loss_rate','loss_quantity','inbound_quantity','outbound_quantity')
                items.append(dict(batch=batch['batch_id'][:8], row=record['source_row'],
                                  values={k:values[k] for k in allowed if k in values}))
        return dict(items=items, more=False)
