import hashlib
import json
import secrets
from datetime import datetime, timezone
from typing import Literal
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from app.database import connect
from app.analytics import active_batches, business_date, initialize_analytics, summarize
from app.fields import FieldName, QUANTITIES


def canonical_values(values):
    result = dict(values)
    if result.get('business_date'):
        parsed = business_date(result['business_date'])
        if parsed:
            result['business_date'] = parsed.isoformat()
    for field in ('received_amount', 'order_amount'):
        if result.get(field) not in (None, ''):
            try:
                amount = Decimal(str(result[field]))
                if amount.is_finite() and amount.adjusted() <= 14:
                    result[field] = format(amount, '.2f')
            except InvalidOperation:
                pass
    return result


class Mapping(BaseModel):
    model_config = ConfigDict(extra='forbid')
    column: int = Field(ge=1, le=100)
    target: FieldName | None


class Proposal(BaseModel):
    mappings: list[Mapping] = Field(min_length=1, max_length=100)
    notes: str = Field(min_length=1, max_length=2000)
    amount_unit: Literal['元', '万元'] = '元'
    preparation_id: str | None = None


class Approval(BaseModel):
    content_hash: str


class AIConsent(BaseModel):
    send_field_names: Literal[True]
    preparation_id: str | None = None


class Commit(BaseModel):
    proposal_id: str
    content_hash: str
    excluded_rows: list[int] = Field(default_factory=list, max_length=5000)
    business_key_fields: list[FieldName] = Field(default_factory=list, max_length=13)
    dataset: str = Field(default='default', pattern=r'^[\w\-]{1,60}$')
    mode: Literal['append', 'snapshot'] = 'append'
    dry_run: bool = False
    expected_revision: str | None = None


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
        initialize_analytics(db)

    def batch(db, id_, user):
        row = db.execute('SELECT * FROM imports WHERE id=? AND tenant_id=?', (id_, user['tenant_id'])).fetchone()
        if not row or (user['role'] != 'owner' and row['uploader_id'] != user['id']):
            raise HTTPException(404, '记录不存在')
        return row

    @api.post('/api/v1/imports/{id_}/ai-mapping')
    def ai_mapping(id_: str, body: AIConsent, user=Depends(member)):
        import httpx
        from app.deepseek import DeepSeekProvider, MappingResponseError
        with connect(root) as db:
            row = batch(db, id_, user)
            fields = json.loads(row['preview'])['fields']
            if body.preparation_id:
                prepared=db.execute("SELECT body FROM document_reviews WHERE id=? AND batch_id=? AND tenant_id=? AND status='approved'",(body.preparation_id,id_,user['tenant_id'])).fetchone()
                if not prepared:raise HTTPException(409,'解析版本未确认或不属于本文件')
                fields=json.loads(prepared['body'])['fields']
        try:
            from app.model_config import tenant_model_scope
            with tenant_model_scope(root, user['tenant_id']):
                result = DeepSeekProvider.from_env().suggest({'fields': fields}, authorized=True)
        except httpx.TimeoutException:
            raise HTTPException(504, 'DeepSeek 字段映射请求超时，请重试；未自动提交数据') from None
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            reason = {401: '密钥无效或已失效', 402: '账户余额不足',
                      403: '调用权限不足', 429: '请求频率受限，请稍后重试'}.get(code)
            reason = reason or f'上游接口返回 HTTP {code}，请检查模型配置或稍后重试'
            raise HTTPException(502, f'DeepSeek 字段映射失败：{reason}；未自动提交数据') from None
        except httpx.RequestError:
            raise HTTPException(503, '无法连接 DeepSeek，请检查服务端网络与代理；未自动提交数据') from None
        except MappingResponseError as exc:
            reason = {'truncated': '模型输出被截断', 'empty': '模型返回空内容',
                      'invalid_response': '模型响应结构异常',
                      'invalid_mapping': '模型返回的 JSON 不符合字段映射格式'}.get(str(exc), '模型返回的映射无效')
            raise HTTPException(502, f'DeepSeek 字段映射失败：{reason}，请重试或手动映射；未自动提交数据') from None
        except Exception:
            raise HTTPException(503, 'DeepSeek暂不可用，可继续手动映射；未自动提交数据') from None
        return result

    @api.post('/api/v1/imports/{id_}/mapping-proposals')
    def propose(id_: str, body: Proposal, user=Depends(member)):
        with connect(root) as db:
            row = batch(db, id_, user)
            fields = json.loads(row['preview'])['fields']
            preparation=None
            if json.loads(row['preview']).get('document_candidate') and not body.preparation_id:
                raise HTTPException(409,'该表含单据标题或结算区，请先确认单据解析，再使用标准明细映射')
            if body.preparation_id:
                preparation=db.execute("SELECT body,content_hash FROM document_reviews WHERE id=? AND batch_id=? AND tenant_id=? AND status='approved'",(body.preparation_id,id_,user['tenant_id'])).fetchone()
                if not preparation:raise HTTPException(409,'解析版本未确认或不属于本文件')
                fields=json.loads(preparation['body'])['fields']
            columns = [m.column for m in body.mappings]
            targets = [m.target for m in body.mappings if m.target]
            if set(columns) != {f['column'] for f in fields} or len(columns) != len(set(columns)) or len(targets) != len(set(targets)):
                raise HTTPException(422, '每列必须选择一次，标准字段不能重复映射')
            if not targets:
                raise HTTPException(422, '至少映射一个字段')
            payload = body.model_dump()
            payload['source_fields'] = fields
            if preparation:payload['preparation_hash']=preparation['content_hash']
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
        return {'status': 'approved', 'message': '字段模板已保存，可核对入库预览'}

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
            proposal_config=json.loads(proposal['body'])
            if proposal_config.get('preparation_id'):
                prepared=db.execute("SELECT body,content_hash FROM document_reviews WHERE id=? AND batch_id=? AND tenant_id=? AND status='approved'",(proposal_config['preparation_id'],id_,user['tenant_id'])).fetchone()
                if not prepared or prepared['content_hash']!=proposal_config['preparation_hash']:raise HTTPException(409,'绑定的解析版本不匹配')
                records=json.loads(prepared['body'])['records']
            if body.mode == 'snapshot' and user['role'] != 'owner':
                raise HTTPException(403, '整表替换由老板确认提交')
            if len(set(body.business_key_fields)) != len(body.business_key_fields):
                raise HTTPException(422, '业务键字段不能重复')
            exclusions = set(body.excluded_rows)
            if not exclusions.issubset({r['source_row'] for r in records}):
                raise HTTPException(422, '排除行不在数据范围内')
            digest = hashlib.sha256(json.dumps([body.proposal_id, body.content_hash, sorted(exclusions)]).encode()).hexdigest()
            if body.business_key_fields or body.dataset != 'default' or body.mode != 'append':
                digest = hashlib.sha256(json.dumps([digest, sorted(body.business_key_fields), body.dataset, body.mode]).encode()).hexdigest()
            existing = db.execute('SELECT * FROM committed_batches WHERE batch_id=?', (id_,)).fetchone()
            if existing:
                if existing['commit_hash'] != digest:
                    raise HTTPException(409, '该批次已入库，暂不支持覆盖；请走后续更正流程')
                return {'status': 'committed', 'duplicate': True, 'row_count': len(json.loads(existing['records']))}
            proposal_config = json.loads(proposal['body'])
            mapping = proposal_config['mappings']
            multiplier = Decimal(10000) if proposal_config.get('amount_unit') == '万元' else Decimal(1)
            normalized = []
            errors = []
            previous_rows = active_batches(db, user['tenant_id'], body.dataset)
            revision = summarize(previous_rows)['data_revision']
            if body.expected_revision and body.expected_revision != revision:
                raise HTTPException(409, '已有数据发生变化，请重新预览入库影响')
            existing_keys = {}
            if body.business_key_fields and body.mode == 'append':
                for previous in previous_rows:
                    for old in json.loads(previous['records']):
                        old_values = canonical_values(old['values'])
                        key = tuple(old_values.get(field) for field in body.business_key_fields)
                        if all(value not in (None, '') for value in key):
                            existing_keys[key] = old_values
            seen_keys = {}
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
                            if not number.is_finite() or number.as_tuple().exponent < -2 or number.adjusted() > 14:
                                raise InvalidOperation
                            value = format(number * multiplier, '.2f')
                        except InvalidOperation:
                            errors.append({'row': row['source_row'], 'column': m['column'], 'reason': '金额必须为最多两位小数的有限数字'})
                    values[m['target']] = value
                    if m['target'] in QUANTITIES or m['target'] == 'loss_rate':
                        if value:
                            try:
                                number = Decimal(value.rstrip('%'))
                                if value.endswith('%'):
                                    number /= 100
                                if not number.is_finite() or number < 0 or number.adjusted() > 14:
                                    raise InvalidOperation
                                if m['target'] == 'loss_rate' and number > 1:
                                    raise InvalidOperation
                                values[m['target']] = format(number, 'f')
                            except InvalidOperation:
                                errors.append({'row': row['source_row'], 'reason': '数量需为非负数，损耗率需为0至1小数或带%格式'})
                    if m['target'] == 'business_date' and value:
                        parsed = business_date(value)
                        if parsed is None:
                            errors.append({'row': row['source_row'], 'reason': '业务日期无效'})
                        else:
                            values[m['target']] = parsed.isoformat()
                if body.business_key_fields:
                    key = tuple(values.get(field) for field in body.business_key_fields)
                    if any(value in (None, '') for value in key):
                        errors.append({'row': row['source_row'], 'reason': '业务键字段不能为空'})
                        continue
                    if key in existing_keys or key in seen_keys:
                        old_values = existing_keys.get(key, seen_keys.get(key))
                        if old_values != values:
                            errors.append({'row': row['source_row'], 'reason': '相同业务键的记录内容冲突，请核对或由老板整表替换'})
                            continue
                        skipped_duplicates += 1
                        continue
                    seen_keys[key] = values
                normalized.append({'source_row': row['source_row'], 'values': values})
            if errors:
                raise HTTPException(422, {'message': '存在无效字段或业务键冲突，未入库', 'errors': errors[:30]})
            if not normalized and not skipped_duplicates:
                raise HTTPException(422, '没有可入库记录')
            if body.dry_run:
                return {'status': 'preview', 'row_count': len(normalized), 'skipped_duplicates': skipped_duplicates,
                        'replaced_batches': len(previous_rows) if body.mode == 'snapshot' else 0,
                        'expected_revision': revision, 'mode': body.mode, 'dataset': body.dataset}
            now = datetime.now(timezone.utc).isoformat()
            db.execute('INSERT INTO committed_batches VALUES(?,?,?,?,?,?,?,?)',
                       (id_, user['tenant_id'], body.proposal_id, digest, json.dumps(normalized, ensure_ascii=False),
                        json.dumps(sorted(exclusions)), user['id'], now))
            if body.mode == 'snapshot':
                for previous in previous_rows:
                    db.execute('INSERT INTO batch_policies VALUES(?,?,?,?,?,?) ON CONFLICT(batch_id) DO UPDATE SET active=0',
                               (previous['batch_id'], user['tenant_id'], body.dataset, 'append', 0, '{}'))
            db.execute('INSERT INTO batch_policies VALUES(?,?,?,?,?,?)',
                       (id_, user['tenant_id'], body.dataset, body.mode, 1, json.dumps(body.model_dump())))
            db.execute('INSERT INTO audit_logs VALUES(?,?,?,?,?,?)',
                       (secrets.token_hex(16), user['tenant_id'], user['id'], 'import.commit', id_, now))
        return {'status': 'committed', 'duplicate': False, 'row_count': len(normalized), 'skipped_duplicates': skipped_duplicates,
                'business_key_fields': body.business_key_fields}

    @api.get('/api/v1/dashboard/summary')
    def dashboard_summary(user=Depends(member), start: str | None = None, end: str | None = None, dataset: str = 'default', material: str | None = None, profile: Literal['all', 'auto', 'sales', 'production'] = 'all'):
        if user['role'] != 'owner':
            raise HTTPException(403, '仅老板可查看经营汇总')
        with connect(root) as db:
            rows = active_batches(db, user['tenant_id'], dataset)
            if profile != 'all':
                from app.analytics import dashboard_facts
                return dashboard_facts(rows, start, end, material, profile)
            return summarize(rows, start, end, material=material)
