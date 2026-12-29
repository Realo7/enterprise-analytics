import json
from uuid import uuid4

import pytest

from test_app import client, auth
from app.analytics import business_date


def intake(client, owner, csv, dataset='default', mode='append', keys=None, dry_run=False):
    upload = client.post('/api/v1/imports/preview', headers=owner, files={'file': ('report.csv', csv.encode())})
    assert upload.status_code == 200, upload.text
    batch = upload.json()['id']
    fields = upload.json()['preview']['fields']
    proposal = client.post(f'/api/v1/imports/{batch}/mapping-proposals', headers=owner, json={
        'mappings': [{'column': f['column'], 'target': f['target']} for f in fields],
        'notes': '订单明细，金额为元，日期为业务日', 'amount_unit': '元'}).json()
    approved = client.post(f'/api/v1/mapping-proposals/{proposal["id"]}/approve', headers=owner,
                           json={'content_hash': proposal['content_hash']})
    assert approved.status_code == 200
    body = {'proposal_id': proposal['id'], 'content_hash': proposal['content_hash'], 'dataset': dataset,
            'mode': mode, 'business_key_fields': keys or [], 'dry_run': dry_run}
    return client.post(f'/api/v1/imports/{batch}/commit', headers=owner, json=body), batch, body


CSV = '订单号,业务员,日期,实收\nold,A,2026-11-01,100\nnew,A,2026-11-08,150'


def report_body(**changes):
    return {'request_id': str(uuid4()), 'start': '2026-11-08', 'end': '2026-11-08', **changes}


def test_reports_real_flow_permissions_snapshot_and_quota(client):
    owner = auth(client, 'owner')
    assert intake(client, owner, CSV)[0].status_code == 200
    body = report_body()
    response = client.post('/api/v1/reports', headers=owner, json=body)
    assert response.status_code == 202, response.text
    id_ = response.json()['id']
    result = client.get(f'/api/v1/reports/{id_}', headers=owner).json()
    assert result['status'] == 'ready' and result['engine'] == 'rules'
    facts = {f['id']: f for f in result['result']['facts']}
    assert facts['received_amount']['value'] == '150.00'
    assert result['result']['source_batches']
    assert client.post('/api/v1/reports', headers=owner, json=body).json()['id'] == id_
    assert client.get('/api/v1/reports', headers=owner).json()['quota']['used'] == 1
    for name in ['employee', 'other']:
        forbidden = client.get(f'/api/v1/reports/{id_}', headers=auth(client, name))
        assert forbidden.status_code in (403, 404)
    assert client.post('/api/v1/reports', headers=owner, json=report_body()).status_code == 202
    assert client.post('/api/v1/reports', headers=owner, json=report_body()).status_code == 429
    assert client.post('/api/v1/reports', headers=owner, json=report_body(kind='daily')).status_code == 202
    assert client.post('/api/v1/reports', headers=owner, json=report_body(use_ai=True)).status_code == 422


def test_model_validation_failure_falls_back_without_charge(client, monkeypatch):
    owner = auth(client, 'owner')
    intake(client, owner, CSV)
    def fail(snapshot):
        raise ValueError('fabricated output')
    monkeypatch.setattr('app.reports.ai_actions', fail)
    response = client.post('/api/v1/reports', headers=owner, json=report_body(use_ai=True, consent_aggregates=True))
    result = client.get('/api/v1/reports/' + response.json()['id'], headers=owner).json()
    assert result['engine'] == 'rules_fallback' and result['error']
    assert client.get('/api/v1/reports', headers=owner).json()['quota']['used'] == 0


def test_model_success_uses_only_validated_actions(client, monkeypatch):
    owner = auth(client, 'owner')
    intake(client, owner, CSV)
    monkeypatch.setattr('app.reports.ai_actions', lambda snapshot: (['keep_tracking'], 'mock'))
    response = client.post('/api/v1/reports', headers=owner, json=report_body(use_ai=True, consent_aggregates=True))
    result = client.get('/api/v1/reports/' + response.json()['id'], headers=owner).json()
    assert result['engine'] == 'deepseek/mock'
    assert [b['title'] for b in result['result']['blocks']] == ['概览', '亮点与异常', '周期对比', '建议']


def test_snapshot_dedup_and_revision_preview(client):
    owner = auth(client, 'owner')
    first, batch, _ = intake(client, owner, CSV, keys=['business_id'])
    assert first.status_code == 200, first.text
    later_csv = '订单号,业务员,日期,实收\nnew,A,2026-11-08,150\nthird,A,2026-11-09,200'
    second, _, _ = intake(client, owner, later_csv, keys=['business_id'])
    assert second.json()['row_count'] == 1 and second.json()['skipped_duplicates'] == 1
    conflict, _, _ = intake(client, owner, '订单号,业务员,日期,实收\nnew,A,2026-11-08,999', keys=['business_id'])
    assert conflict.status_code == 422
    snapshot, batch, body = intake(client, owner, '订单号,业务员,日期,实收\nsnap,A,2026-11-10,80', mode='snapshot', dry_run=True)
    assert snapshot.json()['replaced_batches'] == 2
    body['dry_run'] = False
    body['expected_revision'] = snapshot.json()['expected_revision']
    assert client.post(f'/api/v1/imports/{batch}/commit', headers=owner, json=body).status_code == 200
    summary = client.get('/api/v1/dashboard/summary', headers=owner).json()
    assert summary['metrics']['received_amount'] == '80.00'
    assert summary['metrics']['committed_batches'] == 1
    bad = client.get('/api/v1/dashboard/summary?start=2026-02-30', headers=owner)
    assert bad.status_code == 422


def test_dates_and_empty_report(client):
    assert business_date('2026/1/2').isoformat() == '2026-01-02'
    assert business_date('2026-02-30') is None
    owner = auth(client, 'owner')
    assert client.post('/api/v1/reports', headers=owner, json=report_body()).status_code == 422


def test_automatic_schedule_is_idempotent_and_free(client, monkeypatch):
    from datetime import datetime, timezone
    from app.reports import run_schedules
    owner = auth(client, 'owner')
    intake(client, owner, CSV)
    assert client.put('/api/v1/report-schedule', headers=auth(client, 'employee'), json={'enabled': True}).status_code == 403
    assert client.put('/api/v1/report-schedule', headers=owner, json={'enabled': True, 'use_ai': True}).status_code == 422
    assert client.put('/api/v1/report-schedule', headers=owner, json={'enabled': True}).status_code == 200
    # Resolve this isolated app's data root from the route's closure, independent of real customer data.
    route = next(r for r in client.app.routes if getattr(r, 'path', None) == '/api/v1/report-schedule' and 'GET' in getattr(r, 'methods', []))
    root = dict(zip(route.endpoint.__code__.co_freevars, [cell.cell_contents for cell in route.endpoint.__closure__]))['root']
    now = datetime(2026,12,5,tzinfo=timezone.utc)
    run_schedules(root, now)
    run_schedules(root, now)
    reports = client.get('/api/v1/reports', headers=owner).json()
    assert len(reports['items']) == 1
    assert reports['quota']['used'] == 0


def test_layout_is_persistent_and_employee_forbidden(client):
    owner = auth(client, 'owner')
    initial = client.get('/api/v1/dashboard/layout', headers=owner).json()
    config = {'version': initial['version'], 'cards': [{'metric': 'records', 'title': '业务记录'}, {'metric': 'received_amount', 'title': '回款'}]}
    assert client.put('/api/v1/dashboard/layout', headers=owner, json=config).status_code == 200
    assert client.get('/api/v1/dashboard/layout', headers=owner).json()['cards'][0]['metric'] == 'records'
    assert client.put('/api/v1/dashboard/layout', headers=owner, json=config).status_code == 409
    assert client.get('/api/v1/dashboard/layout', headers=auth(client, 'employee')).status_code == 403


def test_model_rejects_fabricated_actions(monkeypatch):
    import httpx
    from types import SimpleNamespace
    from app.reports import ai_actions
    real_client = httpx.Client
    def handler(request):
        payload = json.loads(request.content)
        assert 'batch_id' not in payload['messages'][1]['content']
        return httpx.Response(200, json={'choices': [{'message': {'content': '{"actions":["invent_revenue"]}'}}]})
    monkeypatch.setattr('app.reports.DeepSeekProvider.from_env', lambda: SimpleNamespace(model='fake',api_key='fake'))
    monkeypatch.setattr('app.reports.httpx.Client', lambda **kwargs: real_client(transport=httpx.MockTransport(handler)))
    snapshot = {'current': {'quality': {'undated_records': 0, 'invalid_amounts': 0}}, 'facts': []}
    with pytest.raises(ValueError):
        ai_actions(snapshot)


def test_facts_compare_equal_period_and_year_preserve_zero():
    from app.analytics import fact_pack
    rows = [{'batch_id': 'test', 'commit_hash': 'revision', 'proposal_id': 'approved', 'created_at': 'now',
             'records': json.dumps([
                 {'values': {'business_date': '2025-11-08', 'received_amount': '100.00'}},
                 {'values': {'business_date': '2026-11-07', 'received_amount': '0.00'}},
                 {'values': {'business_date': '2026-11-08', 'received_amount': '150.00'}}])}]
    pack = fact_pack(rows, '2026-11-08', '2026-11-08', 'default')
    amount = next(f for f in pack['facts'] if f['id']=='received_amount')
    assert amount['previous']=='0.00' and amount['change_pct'] is None
    assert amount['year_change_pct']=='50.00'
    assert pack['current']['metrics']['order_amount'] is None


def test_chart_scope_details_and_comparisons(client):
    owner, employee, other = (auth(client, u) for u in ('owner','employee','other'))
    root = '/api/v1/dashboard/'
    chart = dict(name='销售 #1',width=2,height=320,kind='bar')
    config = dict(dataset='default', scope='sales', charts=[chart], version=0)
    assert client.put(root+'charts',headers=employee,json=config).status_code==403
    assert client.put(root+'charts',headers=owner,json=config).status_code==200
    assert client.put(root+'charts',headers=owner,json=config).status_code==409
    assert client.get(root+'charts',headers=other).json()=={}
    assert client.get(root+'charts',headers=owner).json()['sales']['charts']==[chart]
    intake(client,owner,CSV+'\nyear,A,2025-11-08,120')[0].raise_for_status()
    args = dict(profile='auto',start='2026-11-02',end='2026-11-08')
    data=client.get(root+'summary',headers=owner,params=args).json()
    assert data['comparisons']['环比']['received_amount']=='50.00'
    assert data['comparisons']['同比']['received_amount']=='25.00'
    args['profile']='sales'
    assert client.get(root+'rows',headers=employee,params=args).status_code==403
    assert client.get(root+'rows',headers=other,params=args).json()['items']==[]
    rows=client.get(root+'rows',headers=owner,params=args).json()['items']
    assert len(rows)==1 and rows[0]['values']['received_amount']=='150.00'
