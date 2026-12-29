import hashlib
import json
import secrets
from datetime import date, datetime, timezone
from typing import Literal
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from app.database import connect
from app.analytics import active_batches, business_date, initialize_analytics, summarize
from app.fields import FieldName, QUANTITIES, BUSINESS_METRICS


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
    fallback_day: date | None = None
    mappings: list[Mapping] = Field(min_length=1, max_length=100)
    notes: str = Field(min_length=1, max_length=2000)
    amount_unit: Literal['元', '万元'] = '元'
    preparation_id: str | None = None
    record_count_only: bool = False
    recommendation: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class Approval(BaseModel):
    publish: bool = False
    content_hash: str


class AIConsent(BaseModel):
    send_field_names: Literal[True]
    preparation_id: str | None = None


class TemplateImport(BaseModel):
    fallback_day: date | None = None
    model_config = ConfigDict(extra='forbid')
    amount_unit: Literal['元', '万元']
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

    def recommend(db, row, fields, document=None):
        from app.industry import structure, local_plan, digest
        if document:
            records = document['records']
        else:
            stored = db.execute('SELECT records FROM batch_payloads WHERE tenant_id=? AND batch_id=?',
                                (row['tenant_id'], row['id'])).fetchone()
            if not stored:
                raise HTTPException(409, '旧预览缺少明细，请重新上传')
            records = json.loads(stored['records'])
        plan = local_plan(structure({'fields': fields}, records)).model_dump()
        return {'plan': plan, 'hash': digest(plan)}

    @api.get('/api/v1/imports/{id_}/recommendation')
    def recommendation(id_: str, preparation_id: str | None = None, user=Depends(member)):
        with connect(root) as db:
            row = batch(db, id_, user)
            if preparation_id:
                doc = db.execute("""SELECT body FROM document_reviews WHERE tenant_id=? AND batch_id=?
                    AND id=? AND status IN ('draft','approved')""", (user['tenant_id'], id_, preparation_id)).fetchone()
                if not doc:
                    raise HTTPException(404, '解析版本不存在')
                body = json.loads(doc['body'])
                return recommend(db, row, body['fields'], body)
            return recommend(db, row, json.loads(row['preview'])['fields'])

    @api.post('/api/v1/imports/{id_}/ai-mapping')
    def ai_mapping(id_: str, body: AIConsent, user=Depends(member)):
        import httpx
        from app.deepseek import DeepSeekProvider, MappingResponseError
        with connect(root) as db:
            row = batch(db, id_, user)
            fields = json.loads(row['preview'])['fields']
            if body.preparation_id:
                prepared=db.execute("SELECT body FROM document_reviews WHERE id=? AND batch_id=? AND tenant_id=? AND status IN ('draft','approved')",(body.preparation_id,id_,user['tenant_id'])).fetchone()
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
            db.execute('BEGIN IMMEDIATE')
            row = batch(db, id_, user)
            if db.execute('SELECT 1 FROM committed_batches WHERE tenant_id=? AND batch_id=?',
                          (user['tenant_id'],id_)).fetchone():
                raise HTTPException(409,'该批次已入库，无需再次提交审批')
            fields = json.loads(row['preview'])['fields']
            preparation=None
            if json.loads(row['preview']).get('document_candidate') and not body.preparation_id:
                raise HTTPException(409,'该表含单据标题或结算区，请先确认单据解析，再使用标准明细映射')
            if body.preparation_id:
                preparation=db.execute("SELECT body,content_hash FROM document_reviews WHERE id=? AND batch_id=? AND tenant_id=? AND status IN ('draft','approved')",(body.preparation_id,id_,user['tenant_id'])).fetchone()
                if not preparation:raise HTTPException(409,'解析版本未确认或不属于本文件')
                document=json.loads(preparation['body'])
                if document['quality']['blocking']:
                    raise HTTPException(422,'单据校验不通过，请先核对明细和合计')
                fields=document['fields']
            columns = [m.column for m in body.mappings]
            targets = [m.target for m in body.mappings if m.target]
            if set(columns) != {f['column'] for f in fields} or len(columns) != len(set(columns)) or len(targets) != len(set(targets)):
                raise HTTPException(422, '每列必须选择一次，标准字段不能重复映射')
            if not targets and not body.record_count_only:
                raise HTTPException(422, '至少映射一个字段')
            if body.record_count_only and BUSINESS_METRICS.intersection(targets):
                raise HTTPException(422, '已有业务指标，请按标准字段入库')
            payload = body.model_dump(mode='json')
            from app.daily import now
            payload['fallback_day'] = payload['fallback_day'] or now().date().isoformat()
            if not body.record_count_only:
                payload.pop('record_count_only')
            expected = payload.pop('recommendation')
            if expected:
                suggestion = recommend(db, row, fields, document if preparation else None)
                if suggestion['hash'] != expected:
                    raise HTTPException(409, '行业建议有变化，请刷新后重新提交')
                plan = suggestion['plan']
                payload['industry'] = plan['industry']
                if body.record_count_only and len(plan['metrics']) > 1:
                    used = {m[k] for m in plan['metrics'] for k in ('numerator','group_by')}
                    if any(m.target and 'f'+str(m.column) in used for m in body.mappings):
                        raise HTTPException(422, '行业指标列已用于标准映射，请取消行业建议或清除冲突映射')
                    payload['extra_plan'] = plan
            payload['source_fields'] = fields
            if preparation:
                payload['preparation_hash']=preparation['content_hash']
                payload['document_summary']={'rows':len(document['records']),'totals':document['totals'],
                    'warnings':document['quality']['warnings'],'start':document['detail_start'],'end':document['detail_end']}
            encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True)
            digest = hashlib.sha256(encoded.encode()).hexdigest()
            previous = db.execute("""SELECT id, status, content_hash FROM mapping_proposals
                WHERE tenant_id=? AND batch_id=? AND author_id=? AND status='pending'
                ORDER BY created_at DESC LIMIT 1""",(user['tenant_id'],id_,user['id'])).fetchone()
            if previous:
                if previous['content_hash']==digest:
                    return dict(previous)
                raise HTTPException(409,'该文件已有待审批版本，请在字段审批中查看')
            id_new = secrets.token_hex(16)
            db.execute('INSERT INTO mapping_proposals VALUES(?,?,?,?,?,?,?,?,?)',
                       (id_new, user['tenant_id'], id_, user['id'], encoded, digest, 'pending', None, datetime.now(timezone.utc).isoformat()))
        return {'id': id_new, 'content_hash': digest, 'status': 'pending'}

    @api.get('/api/v1/mapping-proposals')
    def proposals(user=Depends(member)):
        with connect(root) as db:
            query = """SELECT p.*, i.filename, u.username AS author_name, c.proposal_id AS committed_id
                FROM mapping_proposals p
                JOIN imports i ON i.id=p.batch_id AND i.tenant_id=p.tenant_id
                JOIN users u ON u.id=p.author_id AND u.tenant_id=p.tenant_id
                LEFT JOIN committed_batches c ON c.batch_id=p.batch_id AND c.tenant_id=p.tenant_id
                WHERE p.tenant_id=?"""
            args = [user['tenant_id']]
            if user['role'] != 'owner':
                query += ' AND p.author_id=?'
                args.append(user['id'])
            rows = db.execute(query + " ORDER BY (p.status='pending') DESC, p.created_at DESC LIMIT 100", args).fetchall()
            return {'items': [{**dict(r), 'body': json.loads(r['body'])} for r in rows]}

    @api.post('/api/v1/mapping-proposals/{id_}/return')
    def return_mapping(id_:str,user=Depends(member)):
        if user['role']!='owner':
            raise HTTPException(403,'只有老板可退回')
        with connect(root) as db:
            changed=db.execute("UPDATE mapping_proposals SET status='returned' WHERE id=? AND tenant_id=? AND status='pending'",
                               (id_,user['tenant_id']))
            if not changed.rowcount:
                raise HTTPException(409,'申请不存在或已处理')
        return {'status':'returned'}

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
            if row['status']=='returned':
                raise HTTPException(409,'申请已退回，请重新提交')
            config=json.loads(row['body'])
            if config.get('preparation_id'):
                doc=db.execute('SELECT * FROM document_reviews WHERE tenant_id=? AND batch_id=? AND id=?',
                    (user['tenant_id'],row['batch_id'],config['preparation_id'])).fetchone()
                if not doc or doc['content_hash']!=config['preparation_hash'] or json.loads(doc['body'])['quality']['blocking']:
                    raise HTTPException(409,'单据版本已变化或明细校验失败，请重新核对')
                if doc['status']=='draft':
                    if not body.publish:
                        raise HTTPException(409,'请同时确认单据、字段和入库')
                    db.execute("UPDATE document_reviews SET status='approved',approved_by=?,notes=?,confirmed_at=? WHERE id=?",
                        (user['id'],'随字段映射一并确认明细',datetime.now(timezone.utc).isoformat(),doc['id']))
            if body.publish:
                targets={m['target'] for m in config['mappings']}
                if not targets.intersection(BUSINESS_METRICS) and not config.get('record_count_only'):
                    raise HTTPException(422,'缺少可展示的数量或金额，请重新建议字段后提交')
            db.execute('UPDATE mapping_proposals SET status=?,approved_by=? WHERE id=? AND status=?', ('approved', user['id'], id_, 'pending'))
            db.execute('INSERT OR IGNORE INTO field_templates VALUES(?,?,?,?,?)',
                       (secrets.token_hex(16), user['tenant_id'], id_, row['body'], datetime.now(timezone.utc).isoformat()))
            if row['status'] == 'pending':
                db.execute('INSERT INTO audit_logs VALUES(?,?,?,?,?,?)',
                           (secrets.token_hex(16), user['tenant_id'], user['id'], 'mapping.approve', id_, datetime.now(timezone.utc).isoformat()))
            if body.publish:
                result=commit_batch(db,row['batch_id'],Commit(proposal_id=id_,content_hash=body.content_hash),user,True)
                profile='generic' if config.get('record_count_only') else 'purchase' if 'purchase_amount' in targets else 'production' if targets.intersection((*QUANTITIES,'loss_rate')) else 'sales'
                return {**result,'profile':profile,'dataset':'default','message':'审批通过，数据已入库'}
        return {'status': 'approved', 'message': '字段模板已保存，可核对入库预览'}

    @api.get('/api/v1/field-templates')
    def templates(user=Depends(member)):
        if user['role'] != 'owner':
            raise HTTPException(403, '仅老板可查看企业模板')
        with connect(root) as db:
            return {'items': [{**dict(r), 'body': json.loads(r['body'])} for r in db.execute(
                'SELECT * FROM field_templates WHERE tenant_id=? ORDER BY created_at DESC', (user['tenant_id'],))]}

    @api.post('/api/v1/imports/{id_}/apply-template')
    def apply_template(id_: str, body: TemplateImport, user=Depends(member)):
        from app.template_import import prepare_reuse
        with connect(root) as db:
            db.execute('BEGIN IMMEDIATE')
            row = batch(db, id_, user)
            result = prepare_reuse(db, row, body, user)
            if result['status'] != 'matched':
                return result
            commit = Commit(proposal_id=result['proposal_id'], content_hash=result['content_hash'])
            saved = commit_batch(db, id_, commit, user, True)
            return {**saved, 'dataset': 'default', 'reused_template': True}

    @api.post('/api/v1/imports/{id_}/commit')
    def commit(id_: str, body: Commit, user=Depends(member)):
        with connect(root) as db:
            db.execute('BEGIN IMMEDIATE')
            return commit_batch(db,id_,body,user)

    def commit_batch(db,id_,body,user,publishing=False):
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
        from app.industry import decimal as parse_number
        extra = proposal_config.get('extra_plan')
        sources = {}
        if extra:
            refs = {m[k] for m in extra['metrics'] for k in ('numerator','group_by')}
            sources = {f['column']: f for f in extra['fields'] if f['id'] in refs}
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
                if m['target'] in ('order_amount', 'received_amount','purchase_amount','purchase_price') and raw:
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
            for column, field in sources.items():
                raw = str(row['values'][column-1]).strip() if column <= len(row['values']) else ''
                if field['kind'] == 'number' and raw and ('%' in raw or parse_number(raw) is None):
                    errors.append({'row': row['source_row'], 'column': column, 'reason': '行业合计列含无效数值'})
                values['extra_' + field['id']] = raw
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
        if normalized and any(f['kind']=='number' and not any(r['values']['extra_'+f['id']] for r in normalized)
                              for f in sources.values()):
            raise HTTPException(422, '已审批行业指标整列为空，请核对后重新提交')
        if errors:
            raise HTTPException(422, {'message': '存在无效字段或业务键冲突，未入库', 'errors': errors[:30]})
        if not normalized and not skipped_duplicates:
            raise HTTPException(422, '没有可入库记录')
        if publishing:
            if not proposal_config.get('record_count_only') and not any(any(r['values'].get(k) not in (None,'') for k in BUSINESS_METRICS) for r in normalized):
                raise HTTPException(422,'没有有效的数量或金额，未入库，请检查映射')
            from app.documents import footer_kind
            if not proposal_config.get('preparation_id') and any(footer_kind(r['values']) in ('subtotal','payable','freight') for r in records):
                raise HTTPException(422,'检测到合计或运费行，请先排除非明细行后再提交')
        if body.dry_run:
            return {'status': 'preview', 'row_count': len(normalized), 'skipped_duplicates': skipped_duplicates,
                    'replaced_batches': len(previous_rows) if body.mode == 'snapshot' else 0,
                    'expected_revision': revision, 'mode': body.mode, 'dataset': body.dataset}
        from app.daily_import import submit_import
        daily_result = submit_import(db, user, proposal, normalized, body, proposal_config)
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
        return {'daily': daily_result, 'status': 'committed', 'duplicate': False, 'row_count': len(normalized), 'skipped_duplicates': skipped_duplicates,
                'business_key_fields': body.business_key_fields}

    @api.get('/api/v1/dashboard/latest')
    def latest_batch(dataset: str = 'default', user=Depends(member)):
        if user['role'] != 'owner':
            raise HTTPException(403, '仅老板可查看经营汇总')
        with connect(root) as db:
            latest = db.execute("""SELECT c.batch_id FROM committed_batches c
                LEFT JOIN batch_policies p ON p.batch_id=c.batch_id AND p.tenant_id=c.tenant_id
                WHERE c.tenant_id=? AND COALESCE(p.active,1)=1 AND COALESCE(p.dataset,'default')=?
                ORDER BY c.created_at DESC,c.batch_id DESC LIMIT 1""", (user['tenant_id'], dataset)).fetchone()
            return {'latest': latest[0] if latest else None}

    @api.get('/api/v1/dashboard/summary')
    def dashboard_summary(user=Depends(member), start: str | None = None, end: str | None = None, dataset: str = 'default', material: str | None = None, profile: Literal['all', 'auto', 'sales', 'production','purchase','generic'] = 'all'):
        if user['role'] != 'owner':
            raise HTTPException(403, '仅老板可查看经营汇总')
        with connect(root) as db:
            rows = active_batches(db, user['tenant_id'], dataset)
            if profile != 'all':
                from app.analytics import dashboard_facts
                result = dashboard_facts(rows, start, end, material, profile)
                if profile == 'auto':
                    from app.industry import mapping_results
                    result['recommendations'] = mapping_results(db, user['tenant_id'], rows, start, end)
                result['latest'] = latest_batch(dataset, user)['latest']
                return result
            return summarize(rows, start, end, material=material)
