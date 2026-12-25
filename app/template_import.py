"""Apply an approved tenant template inside the same transaction as the import."""
import json
import secrets
from datetime import datetime, timezone

from app.documents import fingerprint
from app.fields import BUSINESS_METRICS


def signature(fields):
    return [(f['column'], f['source_name']) for f in fields]


def review(message):
    return {'status': 'review', 'message': message}


def prepare_reuse(db, row, body, user):
    tenant, batch = user['tenant_id'], row['id']
    payload = db.execute('SELECT file_hash,records FROM batch_payloads WHERE tenant_id=? AND batch_id=?',
                         (tenant, batch)).fetchone()
    if not payload:
        return review('旧文件缺少原始数据，请重新上传')
    preview = json.loads(row['preview'])
    for prior in db.execute('''SELECT i.id,i.preview FROM committed_batches c
            JOIN imports i ON i.id=c.batch_id AND i.tenant_id=c.tenant_id
            JOIN batch_payloads b ON b.batch_id=c.batch_id AND b.tenant_id=c.tenant_id
            WHERE c.tenant_id=? AND b.file_hash=?''', (tenant, payload['file_hash'])):
        if json.loads(prior['preview']).get('sheet') == preview.get('sheet'):
            links = db.execute('SELECT day,uid FROM daily_imports WHERE tenant=? AND batch=?',
                               (tenant, prior['id'])).fetchall()
            if links and body.fallback_day and prior['id'] != batch:
                if all(link['day'] != body.fallback_day.isoformat() for link in links):
                    continue
                from app.daily import roster
                if all(link['uid'] != user['id'] for link in links) and any(
                        p['uid']==user['id'] and p['rank']=='employee'
                        for p in roster(db,tenant,body.fallback_day.isoformat())):
                    continue
            return {'status': 'duplicate', 'message': '同一文件的该工作表已入库，未重复追加。'}
    if db.execute('SELECT 1 FROM mapping_proposals WHERE tenant_id=? AND batch_id=?',
                  (tenant, batch)).fetchone():
        return review('本批次已有审批记录，请查看审批进度或重新送审。')
    fields = preview['fields']
    doc = None
    if body.preparation_id:
        prepared = db.execute("""SELECT * FROM document_reviews WHERE id=? AND tenant_id=?
            AND batch_id=? AND status='draft'""", (body.preparation_id, tenant, batch)).fetchone()
        if not prepared or not preview.get('document_candidate'):
            return review('单据解析版本需要复核。')
        doc = json.loads(prepared['body'])
        if doc['quality']['blocking'] or not doc['quality']['full_document_reconciliation']:
            return review('单据校验未通过，请核对明细。')
        if any(doc['spec'].get(k) for k in ('excluded_rows','cell_overrides','public_fields',
                                             'column_names','detail_start','detail_end')):
            return review('单据有自定义范围或修正，请重新送审。')
        fields = doc['fields']
    elif preview.get('document_candidate'):
        return review('请先识别单据范围。')
    names = [f['source_name'].strip() for f in fields]
    if not all(names) or len(names) != len(set(names)):
        return review('表头为空或重复，请核对后送审。')
    candidates = db.execute("""SELECT t.id,t.body,p.batch_id,i.preview,b.options,c.excluded_rows
        FROM field_templates t JOIN mapping_proposals p ON p.id=t.proposal_id AND p.tenant_id=t.tenant_id
        JOIN imports i ON i.id=p.batch_id AND i.tenant_id=t.tenant_id
        LEFT JOIN committed_batches c ON c.proposal_id=p.id AND c.tenant_id=t.tenant_id
        LEFT JOIN batch_policies b ON b.batch_id=c.batch_id AND b.tenant_id=t.tenant_id
        WHERE t.tenant_id=? AND p.status='approved' AND t.body=p.body
        ORDER BY t.created_at DESC,t.rowid DESC""", (tenant,))
    for template in candidates:
        config = json.loads(template['body'])
        if signature(config['source_fields']) != signature(fields):
            continue
        source = json.loads(template['preview'])
        if source.get('header_row') != preview.get('header_row') or bool(config.get('preparation_id')) != bool(doc):
            continue
        if config.get('amount_unit') != body.amount_unit:
            return review('金额单位与已批模板不同，请核对并重新送审。')
        options = json.loads(template['options'] or '{}')
        if (options.get('mode','append') != 'append' or options.get('dataset','default') != 'default'
                or options.get('business_key_fields') or json.loads(template['excluded_rows'] or '[]')):
            return review('原批次使用特殊入库规则，请重新送审。')
        if doc:
            old = db.execute("""SELECT body FROM document_reviews WHERE id=? AND tenant_id=?
                AND batch_id=? AND status='approved' AND content_hash=?""",
                (config['preparation_id'],tenant,template['batch_id'],config['preparation_hash'])).fetchone()
            if not old or json.loads(old['body'])['spec'] != doc['spec']:
                return review('单据解析范围发生变化，请重新送审。')
        break
    else:
        return {'status': 'unmatched'}

    targets = {m['target']: m['column']-1 for m in config['mappings'] if m['target']}
    if not BUSINESS_METRICS.intersection(targets) and not config.get('record_count_only'):
        return review('模板缺少有效指标，请重新送审。')
    records = doc['records'] if doc else json.loads(payload['records'])
    if any(len(r['values']) > len(fields) and any(str(x or '').strip() for x in r['values'][len(fields):])
           for r in records):
        return review('发现超出表头的新数据列，请核对后送审。')
    if 'unit' in targets:
        col = targets['unit']
        prior = db.execute('SELECT records FROM committed_batches WHERE tenant_id=? AND batch_id=?',
                           (tenant,template['batch_id'])).fetchone()
        units = {r['values'].get('unit') for r in json.loads(prior['records'])} if prior else set()
        current = {str(r['values'][col]).strip() if col < len(r['values']) else '' for r in records}
        if not current.issubset(units) or '' in current:
            return review('计量单位新增或缺失，请重新送审。')
    now = datetime.now(timezone.utc).isoformat()
    proposal = secrets.token_hex(16)
    from app.daily import now as local_now
    config['fallback_day'] = (body.fallback_day or local_now().date()).isoformat()
    config.update(source_fields=fields, notes='自动复用企业已审批模板', template_id=template['id'])
    if doc:
        config.update(preparation_id=body.preparation_id, preparation_hash=prepared['content_hash'],
                      document_summary=dict(rows=len(records),totals=doc['totals'],warnings=doc['quality']['warnings'],
                                            start=doc['detail_start'],end=doc['detail_end']))
        db.execute("""UPDATE document_reviews SET status='approved',notes=?,confirmed_at=?
                      WHERE id=? AND tenant_id=?""", ('按已审批模板自动校验',now,body.preparation_id,tenant))
    digest = fingerprint(config)
    db.execute('INSERT INTO mapping_proposals VALUES(?,?,?,?,?,?,?,?,?)',
               (proposal,tenant,batch,user['id'],json.dumps(config,ensure_ascii=False,sort_keys=True),
                digest,'approved',None,now))
    db.execute('INSERT INTO audit_logs VALUES(?,?,?,?,?,?)',
               (secrets.token_hex(16),tenant,user['id'],'mapping.template_reused',proposal,now))
    return {'status':'matched','proposal_id':proposal,'content_hash':digest}
