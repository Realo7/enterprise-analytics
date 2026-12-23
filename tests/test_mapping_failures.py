import json

import httpx
import pytest
from fastapi import HTTPException

from app.database import connect
from app.deepseek import DeepSeekProvider, MappingResponseError
from app.main import create_app
from app.workflow import AIConsent


@pytest.mark.parametrize(('content', 'finish_reason', 'reason'), [
    ('   ', 'stop', 'empty'),
    ('{"mappings":', 'length', 'truncated'),
    ('{"mappings":[{"column":1,"target":"invented"}]}', 'stop', 'invalid_mapping'),
])
def test_mapping_output_failures_are_explicit(content, finish_reason, reason):
    def handler(request):
        payload = json.loads(request.content)
        assert payload['thinking'] == {'type': 'disabled'}
        assert payload['max_tokens'] >= 8000
        assert 'private-value' not in request.content.decode()
        return httpx.Response(200, json={'choices': [
            {'finish_reason': finish_reason, 'message': {'content': content}}]})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        provider = DeepSeekProvider(api_key='fake', model='test', client=client)
        with pytest.raises(MappingResponseError, match=reason):
            provider.suggest({'fields': [{'column': 1, 'source_name': 'amount'}],
                              'samples': ['private-value']}, authorized=True)


@pytest.mark.parametrize(('kind', 'status', 'detail'), [
    ('timeout', 504, '超时'), ('network', 503, '网络'),
    ('upstream', 502, '余额不足'), ('format', 502, '空内容'),
])
def test_mapping_endpoint_reports_safe_failures(tmp_path, monkeypatch, kind, status, detail):
    app = create_app(tmp_path)
    endpoint = next(r.endpoint for r in app.routes
                    if getattr(r, 'path', '') == '/api/v1/imports/{id_}/ai-mapping')
    with connect(tmp_path) as db:
        db.execute('INSERT INTO tenants VALUES(?,?)', ('a', 'Demo'))
        db.execute('INSERT INTO users VALUES(?,?,?,?,?,1)', ('u', 'a', 'u', 'unused', 'owner'))
        db.execute('INSERT INTO imports VALUES(?,?,?,?,?,?,?)',
                   ('batch', 'a', 'u', 'sample.csv', 'hash',
                    json.dumps({'fields': [{'column': 1, 'source_name': 'amount'}]}), 'now'))

    def fail(*args, **kwargs):
        if kind == 'timeout':
            raise httpx.ReadTimeout('private-value')
        if kind == 'network':
            raise httpx.ConnectError('private-value')
        if kind == 'upstream':
            response = httpx.Response(402, text='private-value',
                                      request=httpx.Request('POST', 'https://api.deepseek.com'))
            response.raise_for_status()
        raise MappingResponseError('empty')

    monkeypatch.setattr(DeepSeekProvider, 'from_env', classmethod(fail))
    with pytest.raises(HTTPException) as caught:
        endpoint('batch', AIConsent(send_field_names=True),
                 {'id': 'u', 'tenant_id': 'a', 'role': 'owner'})
    assert caught.value.status_code == status
    assert detail in caught.value.detail
    assert 'private-value' not in caught.value.detail
    with connect(tmp_path) as db:
        assert db.execute('SELECT COUNT(*) FROM mapping_proposals').fetchone()[0] == 0
