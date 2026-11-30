import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.database import connect
from app.main import create_app
from app.workflow import Approval, Mapping, Proposal, Commit


def test_proposal_approval_isolation_and_idempotency(tmp_path):
    app = create_app(tmp_path)
    endpoints = {r.path: r.endpoint for r in app.routes if hasattr(r, 'endpoint')}
    employee = {'id': 'employee', 'tenant_id': 'a', 'role': 'employee'}
    owner = {'id': 'owner', 'tenant_id': 'a', 'role': 'owner'}
    other = {'id': 'other', 'tenant_id': 'b', 'role': 'owner'}
    with connect(tmp_path) as db:
        db.execute('INSERT INTO tenants VALUES(?,?)', ('a', 'Demo'))
        db.execute('INSERT INTO users VALUES(?,?,?,?,?,1)', ('employee', 'a', 'employee', 'unused', 'employee'))
        preview = {'fields': [{'column': 1, 'source_name': '实收'}]}
        db.execute('INSERT INTO imports VALUES(?,?,?,?,?,?,?)', ('batch', 'a', 'employee', 'a.csv', 'hash', json.dumps(preview), 'now'))
        records = [{'source_row': i + 2, 'values': ['800.50']} for i in range(35)]
        db.execute('INSERT INTO batch_payloads VALUES(?,?,?,?,?)', ('batch', 'a', b'fictional', json.dumps(records), 'hash'))
    propose = endpoints['/api/v1/imports/{id_}/mapping-proposals']
    body = Proposal(mappings=[Mapping(column=1, target='received_amount')], notes='实收元，不含未付款订单')
    with pytest.raises(HTTPException) as exc:
        propose('batch', body, other)
    assert exc.value.status_code == 404
    result = propose('batch', body, employee)
    approve = endpoints['/api/v1/mapping-proposals/{id_}/approve']
    confirmation = Approval(content_hash=result['content_hash'])
    with pytest.raises(HTTPException) as exc:
        approve(result['id'], confirmation, employee)
    assert exc.value.status_code == 403
    with pytest.raises(HTTPException) as exc:
        approve(result['id'], Approval(content_hash='stale'), owner)
    assert exc.value.status_code == 409
    assert approve(result['id'], confirmation, owner)['status'] == 'approved'
    approve(result['id'], confirmation, owner)
    templates = endpoints['/api/v1/field-templates'](owner)['items']
    assert len(templates) == 1
    commit = endpoints['/api/v1/imports/{id_}/commit']
    commit_body = Commit(proposal_id=result['id'], content_hash=result['content_hash'], excluded_rows=[36])
    assert commit('batch', commit_body, employee)['row_count'] == 34
    assert commit('batch', commit_body, employee)['duplicate']
    with pytest.raises(HTTPException) as conflict:
        commit('batch', Commit(proposal_id=result['id'], content_hash=result['content_hash']), employee)
    assert conflict.value.status_code == 409
    with pytest.raises(HTTPException):
        commit('batch', commit_body, other)
    summary = endpoints['/api/v1/dashboard/summary'](owner)
    assert summary['metrics']['records'] == 34
    assert summary['metrics']['received_amount'] == '27217.00'
    with pytest.raises(HTTPException) as denied:
        endpoints['/api/v1/dashboard/summary'](employee)
    assert denied.value.status_code == 403
    filtered = endpoints['/api/v1/dashboard/summary'](owner, '2026-01-01', '2026-12-31')
    assert filtered['period'] == {'start': '2026-01-01', 'end': '2026-12-31'}
    assert filtered['metrics']['records'] == 0
    with pytest.raises(HTTPException):
        endpoints['/api/v1/dashboard/summary'](owner, '2026-12-31', '2026-01-01')
    assert endpoints['/api/v1/field-templates'](other)['items'] == []
    assert endpoints['/api/v1/mapping-proposals'](other)['items'] == []
    with pytest.raises(HTTPException):
        propose('batch', Proposal(mappings=[Mapping(column=2, target='received_amount')], notes='bad'), employee)
