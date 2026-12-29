import hashlib
import calendar
import logging
import json
import secrets
import threading
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import UUID, uuid5, NAMESPACE_URL

import httpx
from fastapi import BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.analytics import active_batches, fact_pack, period
from app.database import connect
from app.deepseek import DeepSeekProvider, provider_http_client

ACTIONS = {
    'review_loss': '按物料与规格核对损耗率变化，结合生产部门和原始单据排查差异原因。',
    'review_collection': '核对本期回款进度，结合订单和到账明细逐项确认差异原因。',
    'review_volume': '复核业务量变化的来源，结合渠道与业务明细安排后续跟进。',
    'check_quality': '补齐业务日期和缺失字段，核对汇总范围后重新生成报告。',
    'keep_tracking': '持续跟踪同口径数据，观察下一周期的变化。',
}


class ReportRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    request_id: UUID
    start: str
    end: str
    dataset: str = Field(default='default', pattern=r'^[\w\-]{1,60}$')
    kind: Literal['daily', 'weekly', 'monthly', 'custom'] = 'custom'
    use_ai: bool = False
    consent_aggregates: bool = False


class AISelection(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    actions: list[str] = Field(min_length=1, max_length=3)


def allowed_actions(snapshot):
    result = ['keep_tracking']
    if snapshot['current']['quality']['undated_records'] or snapshot['current']['quality']['invalid_amounts']:
        result.append('check_quality')
    for fact in snapshot['facts']:
        if fact['id'] == 'avg_loss_rate':
            if fact['delta'] and float(fact['delta']) > 0:
                result.append('review_loss')
            continue
        if fact['delta'] and float(fact['delta']) < 0:
            result.append('review_volume' if fact['id'] == 'records' else 'review_collection')
    return list(dict.fromkeys(result))


def ai_actions(snapshot):
    provider = DeepSeekProvider.from_env()
    candidates = allowed_actions(snapshot)
    # Facts contain aggregates and batch IDs. Only aggregate facts and action IDs go to the model.
    payload = {'model': provider.model, 'messages': [
        {'role': 'system', 'content': '根据经营事实选择后续核查建议。只返回JSON对象actions数组，元素必须来自allowed_actions。禁止输出任何其他字段。'},
        {'role': 'user', 'content': json.dumps({'facts': snapshot['facts'], 'allowed_actions': candidates}, ensure_ascii=False)}],
        'response_format': {'type': 'json_object'}, 'max_tokens': 500, 'stream': False}
    with provider_http_client() as client:
        response = client.post('https://api.deepseek.com/chat/completions',
                               headers={'Authorization': f'Bearer {provider.api_key}'}, json=payload)
        response.raise_for_status()
        content = response.json()['choices'][0]['message']['content']
        if not isinstance(content, str) or len(content) > 5000:
            raise ValueError('模型返回内容无效')
        selection = AISelection.model_validate_json(content)
    if any(action not in candidates for action in selection.actions):
        raise ValueError('模型返回未获事实支持的建议')
    return list(dict.fromkeys(selection.actions)), provider.model


def render_report(snapshot, actions, kind):
    overview, changes = [], []
    for fact in snapshot['facts']:
        unit = '%' if fact['unit'] == '%' else ''
        delta_unit = '个百分点' if unit else ''
        if fact['value'] is None:
            overview.append({'text': f"{fact['label']}缺少有效数据。", 'fact_ids': [fact['id']]})
        else:
            overview.append({'text': f"本期{fact['label']}为{fact['value']}{unit}。", 'fact_ids': [fact['id']]})
        if fact['delta'] is not None:
            change = f"{fact['label']}较前一等长周期变化{fact['delta']}{delta_unit}"
            if fact['change_pct'] is not None:
                change += f"，变化幅度{fact['change_pct']}%"
            changes.append({'text': change + '。', 'fact_ids': [fact['id']]})
        if fact.get('year_delta') is not None:
            text = f"{fact['label']}较去年同期变化{fact['year_delta']}{delta_unit}"
            if fact.get('year_change_pct') is not None:
                text += f"，同比变化{fact['year_change_pct']}%"
            changes.append({'text': text+'。', 'fact_ids': [fact['id']]})
    blocks = [{'title': '概览', 'items': overview}]
    if snapshot['current'].get('production', {}).get('available'):
        blocks.append({'title': '统计口径', 'items': [{'text': snapshot['current']['production']['rate_definition'],
                                                  'fact_ids': ['avg_loss_rate']}]})
    if kind != 'daily':
        highlights = [item for item in changes]
        if not highlights:
            highlights = [{'text': '可比数据不足，需补齐上一周期数据。', 'fact_ids': []}]
        blocks += [{'title': '亮点与异常', 'items': highlights},
                   {'title': '周期对比', 'items': changes or [{'text': '上一周期没有可比记录。', 'fact_ids': []}]},
                   {'title': '建议', 'items': [{'text': ACTIONS[action], 'fact_ids': [], 'type': '待验证行动'} for action in actions]}]
    if snapshot['current']['quality']['undated_records']:
        blocks.append({'title': '数据范围', 'items': [{'text': '部分记录缺少可识别业务日期，未纳入所选日期范围。', 'fact_ids': []}]})
    return {'blocks': blocks, 'facts': snapshot['facts'], 'source_batches': snapshot['current']['batches'],
            'period': snapshot['current']['period'], 'previous_period': snapshot['previous_period'],
            'year_previous_period': snapshot.get('year_previous_period'),
            'data_revision': snapshot['current']['data_revision'], 'comparison': snapshot['comparison']}


def finish_report(root, id_, snapshot, body, charge=True):
    engine = 'facts' if body.kind == 'daily' else 'rules'
    error = None
    actions = allowed_actions(snapshot)
    if body.use_ai and body.kind != 'daily':
        try:
            from app.model_config import tenant_model_scope
            with connect(root) as db:
                report = db.execute('SELECT tenant_id FROM operating_reports WHERE id=?',(id_,)).fetchone()
            if report is None:
                raise ValueError('报告不存在')
            with tenant_model_scope(root,report['tenant_id']):
                actions, model = ai_actions(snapshot)
            engine = 'deepseek/' + model
        except Exception:
            engine = 'rules_fallback'
            error = 'DeepSeek调用或输出校验失败，已使用事实模板，未扣本次额度。'
    result = render_report(snapshot, actions, body.kind)
    with connect(root) as db:
        db.execute('UPDATE operating_reports SET status=?,engine=?,result=?,error=?,charged=? WHERE id=? AND status=?',
                   ('ready', engine, json.dumps(result, ensure_ascii=False), error,
                    int(charge and body.kind != 'daily' and error is None), id_, 'generating'))


class ScheduleRequest(BaseModel):
    enabled: bool
    dataset: str = Field(default='default', pattern=r'^[\w\-]{1,60}$')
    use_ai: bool = False
    consent_aggregates: bool = False


def run_schedules(root, now=None):
    """Catch up the previous completed week/month, once per tenant and period."""
    now = now or datetime.now(timezone.utc)
    local = now + timedelta(hours=8)
    today = local.date()
    monday = today - timedelta(days=today.weekday())
    week_end = monday - timedelta(days=1)
    month_end = today.replace(day=1) - timedelta(days=1)
    periods = [('weekly', week_end - timedelta(days=6), week_end),
               ('monthly', month_end.replace(day=1), month_end)]
    with connect(root) as db:
        schedules = db.execute('SELECT * FROM report_schedules WHERE enabled=1').fetchall()
    for config in schedules:
        if config['dataset'].startswith('ai-'):continue
        for kind, first, last in periods:
            request_id = str(uuid5(NAMESPACE_URL, f"{config['tenant_id']}/{config['dataset']}/{kind}/{first}/{last}"))
            with connect(root) as db:
                db.execute('BEGIN IMMEDIATE')
                old = db.execute('SELECT * FROM operating_reports WHERE tenant_id=? AND request_id=?', (config['tenant_id'], request_id)).fetchone()
                cutoff = (now-timedelta(minutes=10)).isoformat()
                if old and (old['status'] == 'ready' or (old['status'] == 'generating' and old['created_at'] >= cutoff)):
                    continue
                snapshot = fact_pack(active_batches(db, config['tenant_id'], config['dataset']), first.isoformat(), last.isoformat(), config['dataset'])
                if not snapshot['current']['metrics']['records']:
                    continue
                body = ReportRequest(request_id=request_id, start=first.isoformat(), end=last.isoformat(), kind=kind,
                                     dataset=config['dataset'], use_ai=bool(config['use_ai']), consent_aggregates=bool(config['use_ai']))
                if old:
                    id_ = old['id']
                    db.execute("UPDATE operating_reports SET status='generating',snapshot=?,result=NULL,error=NULL,created_at=? WHERE id=?",
                               (json.dumps(snapshot,ensure_ascii=False),now.isoformat(),id_))
                else:
                    id_ = secrets.token_hex(16)
                    db.execute('INSERT INTO operating_reports VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                               (id_, config['tenant_id'], request_id, hashlib.sha256(body.model_dump_json().encode()).hexdigest(),
                                'generating', 'scheduled', json.dumps(snapshot, ensure_ascii=False), None, None,
                                now.isoformat(), local.strftime('%Y-%m'), 0))
            finish_report(root, id_, snapshot, body, charge=False)


def install_reports(api, root, member):
    stop = threading.Event()
    def schedule_loop():
        while not stop.is_set():
            try:
                run_schedules(root)
            except Exception:
                logging.getLogger(__name__).warning('自动报告任务暂未完成，将在下一次检查时重试')
            try:
                from app.wecom import run_reminders
                run_reminders(root)
            except Exception:
                logging.getLogger(__name__).warning('团队提醒任务未完成，请检查站内记录')
            stop.wait(60)
    @asynccontextmanager
    async def lifespan(app):
        thread = threading.Thread(target=schedule_loop, daemon=True)
        thread.start()
        try:
            yield
        finally:
            stop.set()
            thread.join(timeout=1)
    api.router.lifespan_context = lifespan
    def require_owner(user):
        if user['role'] != 'owner':
            raise HTTPException(403, '仅老板可查看和生成经营报告')

    @api.get('/api/v1/report-schedule')
    def schedule(user=Depends(member)):
        require_owner(user)
        with connect(root) as db:
            row = db.execute('SELECT dataset,enabled,use_ai FROM report_schedules WHERE tenant_id=?', (user['tenant_id'],)).fetchone()
        return dict(row) if row else {'enabled': False, 'dataset': 'default', 'use_ai': False}

    @api.put('/api/v1/report-schedule')
    def set_schedule(body: ScheduleRequest, user=Depends(member)):
        require_owner(user)
        if body.enabled and body.dataset.startswith('ai-'):
            raise HTTPException(422,'自定义行业数据的自动报告将在下一阶段接入，当前请使用行业大屏查看')
        if body.enabled and body.use_ai and not body.consent_aggregates:
            raise HTTPException(422, '需确认自动报告可发送汇总事实至DeepSeek')
        with connect(root) as db:
            db.execute('INSERT INTO report_schedules VALUES(?,?,?,?,?) ON CONFLICT(tenant_id) DO UPDATE SET dataset=excluded.dataset,enabled=excluded.enabled,use_ai=excluded.use_ai,updated_at=excluded.updated_at',
                       (user['tenant_id'], body.dataset, int(body.enabled), int(body.use_ai), datetime.now(timezone.utc).isoformat()))
        return {'enabled': body.enabled, 'dataset': body.dataset, 'use_ai': body.use_ai}

    @api.post('/api/v1/reports', status_code=202)
    def generate(body: ReportRequest, tasks: BackgroundTasks, user=Depends(member)):
        require_owner(user)
        if body.dataset.startswith('ai-'):
            raise HTTPException(422,'自定义行业数据的经营报告将在下一阶段接入，当前请使用行业大屏查看')
        first, last = period(body.start, body.end)
        if not first or not last:
            raise HTTPException(422, '报告需要日期范围')
        if body.kind == 'daily' and first != last:
            raise HTTPException(422, '每日事实请选择一天')
        if body.kind == 'weekly' and (last-first).days != 6:
            raise HTTPException(422, '周报请选择连续七天')
        if body.kind == 'monthly' and (first.day != 1 or first.month != last.month or first.year != last.year or last.day != calendar.monthrange(last.year,last.month)[1]):
            raise HTTPException(422, '月报请选择完整自然月')
        if body.use_ai and not body.consent_aggregates:
            raise HTTPException(422, '需确认发送经营汇总事实至DeepSeek')
        now = datetime.now(timezone.utc)
        month = (now + timedelta(hours=8)).strftime('%Y-%m')
        request_hash = hashlib.sha256(body.model_dump_json().encode()).hexdigest()
        with connect(root) as db:
            db.execute('BEGIN IMMEDIATE')
            existing = db.execute('SELECT * FROM operating_reports WHERE tenant_id=? AND request_id=?',
                                  (user['tenant_id'], str(body.request_id))).fetchone()
            if existing:
                if existing['request_hash'] != request_hash:
                    raise HTTPException(409, '同一请求编号的报告参数不一致')
                return {'id': existing['id'], 'status': existing['status']}
            # Reservations older than the bounded provider call are recoverable after a stopped process.
            cutoff = (now - timedelta(minutes=10)).isoformat()
            db.execute("UPDATE operating_reports SET status='failed',charged=0,error='生成中断，可重新提交' WHERE tenant_id=? AND status='generating' AND created_at<?", (user['tenant_id'], cutoff))
            used = db.execute('SELECT COALESCE(SUM(charged),0) FROM operating_reports WHERE tenant_id=? AND quota_month=?',
                              (user['tenant_id'], month)).fetchone()[0]
            if body.kind != 'daily' and used >= 2:
                raise HTTPException(429, '本月手动经营报告次数已用完')
            rows = active_batches(db, user['tenant_id'], body.dataset)
            snapshot = fact_pack(rows, body.start, body.end, body.dataset)
            if not snapshot['current']['metrics']['records']:
                raise HTTPException(422, '该周期没有可生成报告的有效记录')
            id_ = secrets.token_hex(16)
            db.execute('INSERT INTO operating_reports VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                       (id_, user['tenant_id'], str(body.request_id), request_hash, 'generating', 'pending',
                        json.dumps(snapshot, ensure_ascii=False), None, None, now.isoformat(), month, int(body.kind != 'daily')))
            db.execute('INSERT INTO audit_logs VALUES(?,?,?,?,?,?)',
                       (secrets.token_hex(16), user['tenant_id'], user['id'], 'report.generate', id_, now.isoformat()))
        tasks.add_task(finish_report, root, id_, snapshot, body)
        return {'id': id_, 'status': 'generating'}

    @api.get('/api/v1/reports')
    def reports(user=Depends(member)):
        require_owner(user)
        with connect(root) as db:
            rows = db.execute('SELECT id,status,engine,created_at,error,charged FROM operating_reports WHERE tenant_id=? ORDER BY created_at DESC LIMIT 100', (user['tenant_id'],)).fetchall()
            month = (datetime.now(timezone.utc) + timedelta(hours=8)).strftime('%Y-%m')
            used = db.execute('SELECT COALESCE(SUM(charged),0) FROM operating_reports WHERE tenant_id=? AND quota_month=?', (user['tenant_id'], month)).fetchone()[0]
        return {'items': [dict(row) for row in rows], 'quota': {'limit': 2, 'used': used, 'remaining': max(0, 2-used)}}

    @api.get('/api/v1/reports/{id_}')
    def report(id_: str, user=Depends(member)):
        require_owner(user)
        with connect(root) as db:
            row = db.execute('SELECT * FROM operating_reports WHERE id=? AND tenant_id=?', (id_, user['tenant_id'])).fetchone()
        if not row:
            raise HTTPException(404, '报告不存在')
        return {'id': row['id'], 'status': row['status'], 'engine': row['engine'], 'error': row['error'],
                'created_at': row['created_at'], 'result': json.loads(row['result']) if row['result'] else None}
