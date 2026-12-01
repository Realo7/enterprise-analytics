import hashlib
import json
import secrets
from datetime import datetime, timezone
from typing import Literal
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from app.database import connect


class Mapping(BaseModel):
    model_config = ConfigDict(extra='forbid')
    column: int = Field(ge=1, le=100)
    target: Literal['employee_name', 'business_date', 'order_amount', 'received_amount'] | None


class Proposal(BaseModel):
    mappings: list[Mapping] = Field(min_length=1, max_length=100)
    notes: str = Field(min_length=1, max_length=2000)


class Approval(BaseModel):
    content_hash: str


class AIConsent(BaseModel):
    send_field_names: Literal[True]


class Commit(BaseModel):
    proposal_id: str
    content_hash: str
    excluded_rows: list[int] = Field(default_factory=list, max_length=5000)
    business_key_fields: list[Literal['employee_name', 'business_date', 'order_amount', 'received_amount']] = Field(default_factory=list, max_length=4)


def install_workflow(api, root, member):
    with connect(root) as db:
        db.executescript('''CREATE TABLE IF NOT EXISTS mapping_proposals(
          id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, batch_id TEXT NOT NULL,
          author_id TEXT NOT NULL, body TEXT NOT NULL, content_hash TEXT NOT NULL,
          status TEXT NOT NULL, approved_by TEXT, created_at TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS field_templates(
          id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, proposal_id TEXT NOT NULL UNIQUE,
          body TEXT NOT NULL, created_at TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS batch_payloads(
          batch_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, original BLOB NOT NULL,
          records TEXT NOT NULL, file_hash TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS committed_batches(
          batch_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, proposal_id TEXT NOT NULL,
          commit_hash TEXT NOT NULL, records TEXT NOT NULL, excluded_rows TEXT NOT NULL,
          created_by TEXT NOT NULL, created_at TEXT NOT NULL);
          INSERT OR IGNORE INTO schema_versions VALUES(2);''')

    def batch(db, id_, user):
        row = db.execute('SELECT * FROM imports WHERE id=? AND tenant_id=?', (id_, user['tenant_id'])).fetchone()
        if not row or (user['role'] != 'owner' and row['uploader_id'] != user['id']):
            raise HTTPException(404, '记录不存在')
        return row

    @api.post('/api/v1/imports/{id_}/ai-mapping')
    def ai_mapping(id_: str, body: AIConsent, user=Depends(member)):
        from app.deepseek import DeepSeekProvider
        with connect(root) as db:
            row = batch(db, id_, user)
            fields = json.loads(row['preview'])['fields']
        try:
            result = DeepSeekProvider.from_env().suggest({'fields': fields}, authorized=True)
        except Exception:
            raise HTTPException(503, 'DeepSeek暂不可用，可继续手动映射；未自动提交数据') from None
        return result

    @api.post('/api/v1/imports/{id_}/mapping-proposals')
    def propose(id_: str, body: Proposal, user=Depends(member)):
        with connect(root) as db:
            row = batch(db, id_, user)
            fields = json.loads(row['preview'])['fields']
            columns = [m.column for m in body.mappings]
            targets = [m.target for m in body.mappings if m.target]
            if set(columns) != {f['column'] for f in fields} or len(columns) != len(set(columns)) or len(targets) != len(set(targets)):
                raise HTTPException(422, '每列必须选择一次，标准字段不能重复映射')
            if not targets:
                raise HTTPException(422, '至少映射一个字段')
            payload = body.model_dump()
            payload['source_fields'] = fields
            encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True)
            digest = hashlib.sha256(encoded.encode()).hexdigest()
            id_new = secrets.token_hex(16)
            db.execute('INSERT INTO mapping_proposals VALUES(?,?,?,?,?,?,?,?,?)',
                       (id_new, user['tenant_id'], id_, user['id'], encoded, digest, 'pending', None, datetime.now(timezone.utc).isoformat()))
        return {'id': id_new, 'content_hash': digest, 'status': 'pending'}

    @api.get('/api/v1/mapping-proposals')
    def proposals(user=Depends(member)):
        with connect(root) as db:
            query = 'SELECT * FROM mapping_proposals WHERE tenant_id=?'
            args = [user['tenant_id']]
            if user['role'] != 'owner':
                query += ' AND author_id=?'
                args.append(user['id'])
            rows = db.execute(query + ' ORDER BY created_at DESC LIMIT 100', args).fetchall()
            return {'items': [{**dict(r), 'body': json.loads(r['body'])} for r in rows]}

    @api.post('/api/v1/mapping-proposals/{id_}/approve')
    def approve(id_: str, body: Approval, user=Depends(member)):
        if user['role'] != 'owner':
            raise HTTPException(403, '仅老板可确认字段口径')
        with connect(root) as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT * FROM mapping_proposals WHERE id=? AND tenant_id=?', (id_, user['tenant_id'])).fetchone()
            if not row:
                raise HTTPException(404, '记录不存在')
            if row['content_hash'] != body.content_hash:
                raise HTTPException(409, '确认内容已变化，请重新查看')
            db.execute('UPDATE mapping_proposals SET status=?,approved_by=? WHERE id=? AND status=?', ('approved', user['id'], id_, 'pending'))
            db.execute('INSERT OR IGNORE INTO field_templates VALUES(?,?,?,?,?)',
                       (secrets.token_hex(16), user['tenant_id'], id_, row['body'], datetime.now(timezone.utc).isoformat()))
            if row['status'] == 'pending':
                db.execute('INSERT INTO audit_logs VALUES(?,?,?,?,?,?)',
                           (secrets.token_hex(16), user['tenant_id'], user['id'], 'mapping.approve', id_, datetime.now(timezone.utc).isoformat()))
        return {'status': 'approved', 'message': '字段模板已保存；业务公式与正式入库尚未开放'}

    @api.get('/api/v1/field-templates')
    def templates(user=Depends(member)):
        if user['role'] != 'owner':
            raise HTTPException(403, '仅老板可查看企业模板')
        with connect(root) as db:
            return {'items': [{**dict(r), 'body': json.loads(r['body'])} for r in db.execute(
                'SELECT * FROM field_templates WHERE tenant_id=? ORDER BY created_at DESC', (user['tenant_id'],))]}

    @api.post('/api/v1/imports/{id_}/commit')
    def commit(id_: str, body: Commit, user=Depends(member)):
        with connect(root) as db:
            db.execute('BEGIN IMMEDIATE')
            batch(db, id_, user)
            proposal = db.execute('SELECT * FROM mapping_proposals WHERE id=? AND tenant_id=? AND batch_id=?',
                                  (body.proposal_id, user['tenant_id'], id_)).fetchone()
            if not proposal or proposal['status'] != 'approved':
                raise HTTPException(422, '请先由老板确认当前批次的字段映射')
            if proposal['content_hash'] != body.content_hash:
                raise HTTPException(409, '字段版本已变化')
            payload = db.execute('SELECT * FROM batch_payloads WHERE batch_id=? AND tenant_id=?',
                                 (id_, user['tenant_id'])).fetchone()
            if not payload:
                raise HTTPException(422, '旧预览没有全量数据，请重新上传原文件')
            records = json.loads(payload['records'])
            exclusions = set(body.excluded_rows)
            if not exclusions.issubset({r['source_row'] for r in records}):
                raise HTTPException(422, '排除行不在数据范围内')
            digest = hashlib.sha256(json.dumps([body.proposal_id, body.content_hash, sorted(exclusions)]).encode()).hexdigest()
            existing = db.execute('SELECT * FROM committed_batches WHERE batch_id=?', (id_,)).fetchone()
            if existing:
                if existing['commit_hash'] != digest:
                    raise HTTPException(409, '该批次已入库，暂不支持覆盖；请走后续更正流程')
                return {'status': 'committed', 'duplicate': True, 'row_count': len(json.loads(existing['records']))}
            mapping = json.loads(proposal['body'])['mappings']
            normalized = []
            errors = []
            existing_keys = set()
            if body.business_key_fields:
                previous_rows = db.execute('SELECT records FROM committed_batches WHERE tenant_id=? AND batch_id<>?', (user['tenant_id'], id_)).fetchall()
                for previous in previous_rows:
                    for old in json.loads(previous['records']):
                        old_values = old['values']
                        key = tuple(old_values.get(field) for field in body.business_key_fields)
                        if all(value not in (None, '') for value in key):
                            existing_keys.add(key)
            seen_keys = set()
            skipped_duplicates = 0
            for row in records:
                if row['source_row'] in exclusions:
                    continue
                values = {}
                for m in mapping:
                    if not m['target']:
                        continue
                    raw = str(row['values'][m['column'] - 1]).strip() if m['column'] <= len(row['values']) else ''
                    value = raw or None
                    if m['target'] in ('order_amount', 'received_amount') and raw:
                        try:
                            number = Decimal(raw)
                            if not number.is_finite() or number.as_tuple().exponent < -2:
                                raise InvalidOperation
                            value = format(number, 'f')
                        except InvalidOperation:
                            errors.append({'row': row['source_row'], 'column': m['column'], 'reason': '金额必须为最多两位小数的有限数字'})
                    values[m['target']] = value
                if body.business_key_fields:
                    key = tuple(values.get(field) for field in body.business_key_fields)
                    if any(value in (None, '') for value in key):
                        errors.append({'row': row['source_row'], 'reason': '业务键字段不能为空'})
                        continue
                    if key in existing_keys or key in seen_keys:
                        skipped_duplicates += 1
                        continue
                    seen_keys.add(key)
                normalized.append({'source_row': row['source_row'], 'values': values})
            if errors:
                raise HTTPException(422, {'message': '存在无效金额，未入库', 'errors': errors[:30]})
            if not normalized:
                raise HTTPException(422, '没有可入库记录')
            now = datetime.now(timezone.utc).isoformat()
            db.execute('INSERT INTO committed_batches VALUES(?,?,?,?,?,?,?,?)',
                       (id_, user['tenant_id'], body.proposal_id, digest, json.dumps(normalized, ensure_ascii=False),
                        json.dumps(sorted(exclusions)), user['id'], now))
            db.execute('INSERT INTO audit_logs VALUES(?,?,?,?,?,?)',
                       (secrets.token_hex(16), user['tenant_id'], user['id'], 'import.commit', id_, now))
        return {'status': 'committed', 'duplicate': False, 'row_count': len(normalized), 'skipped_duplicates': skipped_duplicates,
                'business_key_fields': body.business_key_fields}

    @api.get('/api/v1/dashboard/summary')
    def dashboard_summary(user=Depends(member), start: str | None = None, end: str | None = None):
        if user['role'] != 'owner': raise HTTPException(403, '仅老板可查看经营汇总')
        with connect(root) as db: rows = db.execute('SELECT batch_id,created_at,records FROM committed_batches WHERE tenant_id=? ORDER BY created_at DESC', (user['tenant_id'],)).fetchall()
        if start and len(start) != 10 or end and len(end) != 10:
            raise HTTPException(422, '日期必须使用YYYY-MM-DD格式')
        if start and end and start > end:
            raise HTTPException(422, '开始日期不能晚于结束日期')
        total=0; received=Decimal('0'); orders=Decimal('0'); employees=set(); batches=[]
        for row in rows:
            records=json.loads(row['records']); br=Decimal('0'); bo=Decimal('0')
            for rec in records:
                values=rec['values']
                business_date = str(values.get('business_date') or '')[:10]
                if start and (not business_date or business_date < start): continue
                if end and (not business_date or business_date > end): continue
                total+=1; employees.add(values['employee_name']) if values.get('employee_name') else None
                for key in ('received_amount','order_amount'):
                    if values.get(key):
                        try: number=Decimal(values[key])
                        except Exception: continue
                        if key=='received_amount': received+=number; br+=number
                        else: orders+=number; bo+=number
            if batches and batches[-1]['row_count'] == 0:
                batches.pop()
        return {'status':'ready','period':{'start':start,'end':end},'data_revision':len(rows),'metrics':{'committed_batches':sum(1 for b in batches if b['row_count'] > 0),'records':total,'employees':len(employees),'received_amount':format(received,'f'),'order_amount':format(orders,'f')},'batches':batches}
