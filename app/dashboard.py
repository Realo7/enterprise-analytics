import json
from typing import Literal

from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field

from app.database import connect


class Card(BaseModel):
    metric: Literal['received_amount', 'order_amount', 'records', 'employees', 'committed_batches',
                    'avg_loss_rate', 'materials', 'departments', 'manufacturers', 'rate_observations',
                    'inbound_quantity', 'outbound_quantity', 'loss_quantity']
    title: str = Field(min_length=1, max_length=30)


class Layout(BaseModel):
    dataset: str = Field(default='default', pattern=r'^[\w\-]{1,60}$')
    version: int = Field(ge=0)
    cards: list[Card] = Field(min_length=1, max_length=6)


DEFAULT = [{'metric': key, 'title': title} for key, title in [
    ('received_amount','实收金额'), ('order_amount','成交金额'), ('records','记录数'),
    ('employees','员工数'), ('committed_batches','有效批次')]]

PRODUCTION = [{'metric': key, 'title': title} for key, title in [
    ('avg_loss_rate','平均单据损耗率'), ('records','生产单据'), ('materials','物料种类'),
    ('departments','生产部门'), ('manufacturers','生产厂家'), ('rate_observations','有效损耗率单据')]]


def install_dashboard(api, root, member):
    def owner(user):
        if user['role'] != 'owner':
            raise HTTPException(403, '仅老板可设置大屏')

    @api.get('/api/v1/dashboard/layout')
    def get_layout(dataset: str = 'default', profile: Literal['sales','production'] = 'sales', user=Depends(member)):
        owner(user)
        with connect(root) as db:
            row = db.execute('SELECT * FROM dashboard_layouts WHERE tenant_id=? AND dataset=?', (user['tenant_id'], dataset)).fetchone()
        default = PRODUCTION if profile == 'production' else DEFAULT
        cards = json.loads(row['layout']) if row else default
        allowed = {card['metric'] for card in default}
        if profile == 'production':
            allowed.update(('inbound_quantity', 'outbound_quantity', 'loss_quantity'))
        if any(card['metric'] not in allowed for card in cards):
            cards = default
        return {'dataset': dataset, 'version': row['version'] if row else 0,
                'cards': cards}

    @api.put('/api/v1/dashboard/layout')
    def save_layout(body: Layout, user=Depends(member)):
        owner(user)
        if len({card.metric for card in body.cards}) != len(body.cards):
            raise HTTPException(422, '指标不能重复')
        with connect(root) as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT version FROM dashboard_layouts WHERE tenant_id=? AND dataset=?', (user['tenant_id'], body.dataset)).fetchone()
            version = row['version'] if row else 0
            if version != body.version:
                raise HTTPException(409, '布局版本已变化，请重新打开设置')
            db.execute('INSERT INTO dashboard_layouts VALUES(?,?,?,?) ON CONFLICT(tenant_id,dataset) DO UPDATE SET version=excluded.version,layout=excluded.layout',
                       (user['tenant_id'], body.dataset, version+1, json.dumps([card.model_dump() for card in body.cards], ensure_ascii=False)))
        return {'version': version+1, 'cards': [card.model_dump() for card in body.cards]}
