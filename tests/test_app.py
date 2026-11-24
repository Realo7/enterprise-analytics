import io
import json
import os
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from app.database import connect
from app.deepseek import DeepSeekProvider
from app.imports import PreviewError, preview_file
from app.main import create_app
from app.security import hash_password


@pytest.fixture
def client(tmp_path):
    if os.environ.get('NO_SOCKET_TESTS') == '1':
        pytest.skip('执行环境限制socketpair，HTTP集成测试留待本机运行')
    app = create_app(tmp_path)
    with connect(tmp_path) as db:
        for t in ('a', 'b'):
            db.execute('INSERT INTO tenants VALUES(?,?)', (t, t))
        password_hash = hash_password('test-password-only')
        for name, tenant, role in [('owner', 'a', 'owner'), ('employee', 'a', 'employee'),
                                   ('other', 'b', 'owner'), ('coworker', 'a', 'employee')]:
            db.execute('INSERT INTO users VALUES(?,?,?,?,?,1)',
                       (name, tenant, name, password_hash, role))
    with TestClient(app) as c:
        yield c


def auth(client, username):
    response = client.post('/api/v1/auth/login', json={'username': username, 'password': 'test-password-only'})
    assert response.status_code == 200
    return {'Authorization': 'Bearer ' + response.json()['token']}


def upload(client, headers):
    return client.post('/api/v1/imports/preview', headers=headers,
                       files={'file': ('sales.csv', '公司名,,\n业务员,日期,实收\nA,2026-11-01,800\n合计,,800'.encode())})


def test_auth_and_role_boundary(client):
    assert client.get('/api/v1/imports').status_code == 401
    employee = auth(client, 'employee')
    assert client.get('/api/v1/dashboard', headers=employee).status_code == 403
    assert client.get('/api/v1/dashboard', headers=auth(client, 'owner')).json()['metrics'] == []
    assert client.post('/api/v1/auth/login', json={'username': 'owner', 'password': 'bad'}).status_code == 401
    client.post('/api/v1/auth/logout', headers=employee)
    assert client.get('/api/v1/me', headers=employee).status_code == 401


def test_tenant_and_employee_isolation(client):
    employee = auth(client, 'employee')
    response = upload(client, employee)
    assert response.status_code == 200
    id_ = response.json()['id']
    for username in ('other', 'coworker'):
        headers = auth(client, username)
        assert client.get(f'/api/v1/imports/{id_}', headers=headers).status_code == 404
        assert client.get('/api/v1/imports', headers=headers).json()['items'] == []
    assert client.get(f'/api/v1/imports/{id_}', headers=auth(client, 'owner')).status_code == 200


def test_repeat_and_source_trace(client):
    headers = auth(client, 'employee')
    first, second = upload(client, headers).json(), upload(client, headers).json()
    assert first['id'] == second['id'] and second['duplicate']
    p = first['preview']
    assert p['header_row'] == 2 and p['sample_rows'][0]['source_row'] == 3
    assert p['llm_connected'] is False
    assert p['row_count'] == 2  # subtotal retained for review, never silently removed
    assert p['fields'][2]['target'] == 'received_amount'


def test_xlsx_sheet_selection_and_formulas():
    book = Workbook()
    book.active.title = '说明'
    book.active.append(['说明'])
    sales = book.create_sheet('销售')
    sales.append(['实收', '日期'])
    sales.append(['=1+1', '2026-11-01'])
    buffer = io.BytesIO(); book.save(buffer)
    p = preview_file('sales.xlsx', buffer.getvalue(), sheet='销售', header_row=1)
    assert p['sheet'] == '销售' and p['sample_rows'][0]['values'][0] == '=1+1'


@pytest.mark.parametrize('filename,data', [('x.xls', b'bad'), ('x.xlsx', b'broken'), ('x.csv', b''),
                                          ('x.csv', b'a,' * 101), ('x.csv', b'x' * (5*1024*1024+1))],
                         ids=['broken-xls', 'broken-xlsx', 'empty', 'too-many-columns', 'oversize'])
def test_reject_invalid(filename, data):
    with pytest.raises(PreviewError):
        preview_file(filename, data)


def test_unknown_header_and_invalid_row():
    p = preview_file('x.csv', '神秘字段,金额\na,100'.encode())
    assert p['fields'][0]['target'] is None
    with pytest.raises(PreviewError):
        preview_file('x.csv', b'a,b\n1,2', header_row=10)


def test_deepseek_minimizes_input_and_validates():
    def handler(request):
        payload = json.loads(request.content)
        assert 'phone-secret' not in json.dumps(payload)
        return httpx.Response(200, json={'choices': [{'message': {'content': json.dumps({
            'mappings': [{'column': 1, 'target': 'received_amount', 'needs_confirmation': True}]})}}]})
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        provider = DeepSeekProvider(api_key='fake-test-key', model='test-model', client=client)
        with pytest.raises(ValueError):
            provider.suggest({'fields': []})
        result = provider.suggest({'fields': [{'column': 1, 'source_name': '实收'}],
                                   'samples': ['phone-secret']}, authorized=True)
        assert result['mappings'][0]['needs_confirmation'] is True


def test_deepseek_rejects_out_of_range_output():
    def handler(request):
        return httpx.Response(200, json={'choices': [{'message': {'content': json.dumps({
            'mappings': [{'column': 9, 'target': None, 'needs_confirmation': True}]})}}]})
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        provider = DeepSeekProvider(api_key='fake-test-key', model='test-model', client=client)
        with pytest.raises(ValueError):
            provider.suggest({'fields': [{'column': 1, 'source_name': '实收'}]}, authorized=True)


def test_static_page_and_no_credentials_exposed(client):
    response = client.get('/')
    assert response.status_code == 200
    assert 'Content-Security-Policy' in response.headers
    assert client.get('/.local/demo-accounts.json').status_code == 404
    assert client.get('/api/v1/health').json()['mode'] == 'local-development'


def test_http_mapping_approval_and_commit(client):
    employee = auth(client, 'employee')
    owner = auth(client, 'owner')
    batch = upload(client, employee).json()['id']
    mapping = {'mappings': [{'column': 1, 'target': 'employee_name'}, {'column': 2, 'target': 'business_date'},
                            {'column': 3, 'target': 'received_amount'}], 'notes': '实收元，日期为业务日'}
    response = client.post(f'/api/v1/imports/{batch}/mapping-proposals', headers=employee, json=mapping)
    assert response.status_code == 200
    proposal = response.json()
    assert client.post(f'/api/v1/mapping-proposals/{proposal["id"]}/approve', headers=employee,
                       json={'content_hash': proposal['content_hash']}).status_code == 403
    assert client.post(f'/api/v1/mapping-proposals/{proposal["id"]}/approve', headers=owner,
                       json={'content_hash': proposal['content_hash']}).status_code == 200
    commit = {'proposal_id': proposal['id'], 'content_hash': proposal['content_hash'], 'excluded_rows': [4]}
    result = client.post(f'/api/v1/imports/{batch}/commit', headers=employee, json=commit)
    assert result.status_code == 200 and result.json()['row_count'] == 1
    assert client.post(f'/api/v1/imports/{batch}/commit', headers=employee, json=commit).json()['duplicate']


def test_route_authorization_without_socket(tmp_path):
    app = create_app(tmp_path)
    endpoints = {r.path: r.endpoint for r in app.routes if hasattr(r, 'endpoint')}
    with connect(tmp_path) as db:
        db.execute('INSERT INTO tenants VALUES(?,?)', ('tenant-a', 'A'))
        db.execute('INSERT INTO users VALUES(?,?,?,?,?,1)',
                   ('owner', 'tenant-a', 'owner', hash_password('password-for-test'), 'owner'))
        db.execute('INSERT INTO imports VALUES(?,?,?,?,?,?,?)',
                   ('batch-a', 'tenant-a', 'owner', 'test.csv', 'test-hash', '{}', '2026-11-24'))
    result = endpoints['/api/v1/auth/login'](SimpleNamespace(username='owner', password='password-for-test'))
    # Resolve actual authentication dependency as the router would, without an event loop.
    route = next(r for r in app.routes if getattr(r, 'path', None) == '/api/v1/me')
    get_member = route.dependant.dependencies[0].call
    owner = get_member(SimpleNamespace(credentials=result['token']))
    assert owner['tenant_id'] == 'tenant-a'
    async def read_file(limit):
        return '业务员,实收\nA,800'.encode()
    async def close_file():
        return None
    fake_file = SimpleNamespace(filename='sales.csv', read=read_file, close=close_file)
    # In-memory read and close complete synchronously, so this coroutine needs no event loop.
    def finish(coroutine):
        with pytest.raises(StopIteration) as completed:
            coroutine.send(None)
        return completed.value.value
    preview = endpoints['/api/v1/imports/preview']
    one = finish(preview(file=fake_file, sheet=None, header_row=None, user=owner))
    two = finish(preview(file=fake_file, sheet=None, header_row=None, user=owner))
    assert one['id'] == two['id'] and two['duplicate']
    from scripts.build_xls_sample import workbook_bytes
    async def read_xls(limit):
        return workbook_bytes()
    xls_file = SimpleNamespace(filename='legacy.xls', read=read_xls, close=close_file)
    xls_result = finish(preview(file=xls_file, sheet='销售', header_row=None, user=owner))
    assert xls_result['preview']['fields'][2]['target'] == 'received_amount'
    assert endpoints['/api/v1/imports/{id_}']('batch-a', owner)['id'] == 'batch-a'
    assert len(endpoints['/api/v1/imports'](owner)['items']) == 3
    employee = {'tenant_id': 'tenant-a', 'id': 'another', 'role': 'employee'}
    assert endpoints['/api/v1/imports'](employee)['items'] == []
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as forbidden:
        endpoints['/api/v1/dashboard'](employee)
    assert forbidden.value.status_code == 403
    for user in [employee, {'tenant_id': 'tenant-b', 'id': 'owner-b', 'role': 'owner'}]:
        with pytest.raises(HTTPException) as missing:
            endpoints['/api/v1/imports/{id_}']('batch-a', user)
        assert missing.value.status_code == 404
