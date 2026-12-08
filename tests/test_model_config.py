import json
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

from app.database import connect
from app.deepseek import DeepSeekProvider
from app.model_config import protect,tenant_model_scope
from test_app import client,auth

KEY='sk-demo-tenant-a-configuration-1234'
OTHER_KEY='sk-demo-tenant-b-configuration-5678'


def save(client,owner,key=KEY):
    response=client.put('/api/v1/settings/deepseek',headers=owner,json={'api_key':key,'model':'mock-model'})
    assert response.status_code==200,response.text
    return response


def test_settings_owner_only_and_validation_never_echoes_secret(client):
    employee=auth(client,'employee')
    for method,path in [('get',''),('put',''),('delete',''),('post','/test')]:
        kwargs={'headers':employee}
        if method=='put':kwargs['json']={'api_key':KEY,'model':'mock-model'}
        assert getattr(client,method)('/api/v1/settings/deepseek'+path,**kwargs).status_code==403
    owner=auth(client,'owner')
    invalid=[{'api_key':'sensitive invalid key'}, {'api_key':{'value':KEY}}, {'api_key':KEY,'unexpected':KEY}, {'api_key':KEY,KEY:'unknown field'}, {'api_key':KEY,'model':KEY}]
    for body in invalid:
        response=client.put('/api/v1/settings/deepseek',headers=owner,json=body)
        assert response.status_code==422
        assert KEY not in response.text and 'sensitive invalid key' not in response.text


def test_settings_encrypt_preserve_remove_and_scope(client,tmp_path,monkeypatch):
    owner=auth(client,'owner');other=auth(client,'other')
    monkeypatch.setattr('app.settings.load_local_model_settings',lambda:None)
    monkeypatch.setenv('DEEPSEEK_API_KEY','fake-server-only-key')
    monkeypatch.setenv('DEEPSEEK_MODEL','server-model')
    response=save(client,owner)
    assert KEY not in response.text and response.json()['masked_key'].endswith('1234')
    assert client.get('/api/v1/settings/deepseek',headers=other).json()['source']=='server'
    save(client,other,OTHER_KEY)
    with connect(tmp_path) as db:
        stored=db.execute('SELECT encrypted_key FROM tenant_model_settings WHERE tenant_id=?',('a',)).fetchone()['encrypted_key']
        assert KEY.encode() not in bytes(stored)
        assert protect(bytes(stored),'a',decrypt=True).decode()==KEY
        with pytest.raises(RuntimeError): protect(bytes(stored),'b',decrypt=True)
        assert KEY not in str([dict(row) for row in db.execute('SELECT * FROM model_settings_audit')])
    assert KEY.encode() not in (tmp_path/'development.sqlite3').read_bytes()
    def read(tenant):
        with tenant_model_scope(tmp_path,tenant):return DeepSeekProvider.from_env().api_key
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(read,['a','b','a','b']))==[KEY,OTHER_KEY,KEY,OTHER_KEY]
    assert DeepSeekProvider.from_env().api_key=='fake-server-only-key'
    update=client.put('/api/v1/settings/deepseek',headers=owner,json={'api_key':None,'model':'updated-model'})
    assert update.status_code==200
    with tenant_model_scope(tmp_path,'a'):
        assert DeepSeekProvider.from_env().model=='updated-model'
        assert DeepSeekProvider.from_env().api_key==KEY
    assert client.delete('/api/v1/settings/deepseek',headers=owner).json()['source']=='disabled'
    with tenant_model_scope(tmp_path,'a'):
        with pytest.raises(ValueError):DeepSeekProvider.from_env()
    with tenant_model_scope(tmp_path,'b'):assert DeepSeekProvider.from_env().api_key==OTHER_KEY
    with connect(tmp_path) as db:assert db.execute('SELECT encrypted_key FROM tenant_model_settings WHERE tenant_id=?',('a',)).fetchone()['encrypted_key'] is None


def test_connection_test_uses_saved_key_and_redacts_provider_errors(client,monkeypatch):
    owner=auth(client,'owner');save(client,owner)
    def success(request):
        assert request.headers['Authorization']=='Bearer '+KEY
        payload=json.loads(request.content)
        assert payload['model']=='mock-model' and payload['messages']==[{'role':'user','content':'Reply only OK.'}]
        return httpx.Response(200,json={'choices':[{'message':{'content':'OK'}}]})
    monkeypatch.setattr('app.deepseek.provider_http_client',lambda **_:httpx.Client(transport=httpx.MockTransport(success)))
    result=client.post('/api/v1/settings/deepseek/test',headers=owner)
    assert result.status_code==200 and result.json()['ok']
    assert KEY not in result.text
    monkeypatch.setattr('app.deepseek.provider_http_client',lambda **_:httpx.Client(transport=httpx.MockTransport(lambda _:httpx.Response(401,text=KEY))))
    result=client.post('/api/v1/settings/deepseek/test',headers=owner)
    assert result.status_code==502 and KEY not in result.text


def test_mapping_industry_and_report_use_tenant_configuration(client,monkeypatch):
    from test_industry import plan
    from test_operating_reports import intake,CSV,report_body
    owner=auth(client,'owner');save(client,owner)
    upload=client.post('/api/v1/imports/preview',headers=owner,files={'file':('sample.csv','日期,分类,金额,工时\n2026-11-01,A,100,2'.encode())}).json()
    calls=[]
    def mapping(request):
        calls.append(request.headers['Authorization'])
        return httpx.Response(200,json={'choices':[{'message':{'content':json.dumps({'mappings':[{'column':1,'target':'business_date','needs_confirmation':True}]})}}]})
    monkeypatch.setattr('app.deepseek.provider_http_client',lambda **_:httpx.Client(transport=httpx.MockTransport(mapping)))
    assert client.post('/api/v1/imports/'+upload['id']+'/ai-mapping',headers=owner,json={'send_field_names':True}).status_code==200
    assert calls==['Bearer '+KEY]
    def design(*_):
        assert DeepSeekProvider.from_env().api_key==KEY
        return plan()
    monkeypatch.setattr('app.industry.design_plan',design)
    assert client.post('/api/v1/imports/'+upload['id']+'/industry-plans',headers=owner,json={'consent_structure':True}).status_code==200
    intake(client,owner,CSV)
    def actions(snapshot):
        provider=DeepSeekProvider.from_env()
        assert provider.api_key==KEY
        return ['keep_tracking'],provider.model
    monkeypatch.setattr('app.reports.ai_actions',actions)
    report=client.post('/api/v1/reports',headers=owner,json=report_body(use_ai=True,consent_aggregates=True))
    saved=client.get('/api/v1/reports/'+report.json()['id'],headers=owner).json()
    assert saved['engine']=='deepseek/mock-model'
