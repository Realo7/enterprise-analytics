import json

import pytest
from pydantic import ValidationError

from app import industry
from app.industry import IndustryPlan, calculate, structure
from test_app import client, auth


def plan():
    return IndustryPlan.model_validate({'industry':'维修服务','fields':[
        {'id':'f1','column':1,'label':'工单日期','kind':'date','unit':''},
        {'id':'f2','column':2,'label':'维修类型','kind':'category','unit':''},
        {'id':'f3','column':3,'label':'收费金额','kind':'number','unit':'元'},
        {'id':'f4','column':4,'label':'服务工时','kind':'number','unit':'小时'}],
        'metrics':[{'id':'m1','label':'单位工时收入','operation':'ratio','numerator':'f3','denominator':'f4','group_by':'f2','unit':'元/小时','description':'相同有效行收费金额合计除以工时合计，按类型分组'},
                   {'id':'m2','label':'总工单数','operation':'count','numerator':None,'denominator':None,'group_by':None,'unit':'单','description':'每行是一张工单'}],
        'date_field':'f1','questions':['请确认每行一张工单，以及金额/工时单位']})


def records():
    return [{'source_row':2,'values':['2026-11-01','A','100','2']},
            {'source_row':3,'values':['2026-11-02','A','200','']},
            {'source_row':4,'values':['2026-11-03','B','50','0']}]


def test_industry_calculation_uses_paired_rows_and_no_cross_group_total():
    result=calculate(plan(),records())
    assert result['metrics'][0]['value'] is None
    assert result['metrics'][0]['valid_rows']==2
    assert result['metrics'][0]['invalid_rows']==1
    assert result['metrics'][0]['groups'][0]['value']=='50'
    assert result['metrics'][0]['groups'][1]['value'] is None
    assert result['metrics'][1]['value']=='3'
    assert calculate(plan(),records(),'2026-11-02','2026-11-03')['row_count']==2


def test_industry_schema_rejects_code_unknown_refs_and_omitted_fields():
    value=plan().model_dump();value['metrics'][0]['operation']='eval'
    with pytest.raises(ValidationError): IndustryPlan.model_validate(value)
    value=plan().model_dump();value['metrics'][0]['numerator']='f99'
    with pytest.raises(ValidationError): IndustryPlan.model_validate(value)
    with pytest.raises(ValueError): industry.validate_source(plan(),{'fields':[{'column':1}]})


def test_industry_profile_does_not_send_business_values():
    profile=structure({'fields':[{'column':1,'source_name':'客户'},{'column':2,'source_name':'金额'}]},[{'values':['Secret Customer','1234567']}])
    assert 'Secret Customer' not in json.dumps(profile)
    assert '1234567' not in json.dumps(profile)
    assert profile['fields'][1]['numeric_count']==1


@pytest.mark.parametrize('operation,unit,expected',[
    ('sum','元','350'),('avg','元','116.6667'),('min','元','50'),('max','元','200'),
    ('difference','元','148'),('distinct_count','种','3'),('count','条','3')])
def test_industry_operations(operation,unit,expected):
    value=plan().model_dump()
    if operation=='difference': value['fields'][3]['unit']='元'
    value['metrics']=[{'id':'m1','label':'测试指标','operation':operation,'numerator':None if operation=='count' else 'f3',
                       'denominator':'f4' if operation=='difference' else None,'group_by':None,'unit':unit,'description':'测试口径'}]
    result=calculate(IndustryPlan.model_validate(value),records())
    assert result['metrics'][0]['value']==expected
    assert result['metrics'][0]['formula']


def test_industry_binary_flag_percent_and_negative_difference():
    value=plan().model_dump();m=value['metrics'][0]
    value['fields'][2]['unit']='0/1'
    m.update(operation='avg',numerator='f3',denominator=None,group_by=None,unit='%')
    result=calculate(IndustryPlan.model_validate(value),[{'values':['2026-11-01','A','1','0']},{'values':['2026-11-01','A','0','0']}])
    assert result['metrics'][0]['value']=='50'
    value['fields'][2]['unit']='元';value['fields'][3]['unit']='元'
    m.update(operation='difference',denominator='f4',unit='元')
    result=calculate(IndustryPlan.model_validate(value),[{'values':['2026-11-01','A','1','2']}])
    assert result['metrics'][0]['value']=='-1'


def test_industry_rejects_implicit_unit_conversion():
    value=plan().model_dump();value['metrics'][0].update(operation='difference',unit='元')
    with pytest.raises(ValidationError): IndustryPlan.model_validate(value)
    value=plan().model_dump();value['metrics'][0].update(operation='sum',denominator=None,unit='万元')
    with pytest.raises(ValidationError): IndustryPlan.model_validate(value)


def upload(client,owner,filename='repair.csv',content=None):
    return client.post('/api/v1/imports/preview',headers=owner,files={'file':(filename,content or '日期,维修类型,收费,工时\n2026-11-01,A,100,2\n2026-11-02,A,200,4'.encode())}).json()['id']


def test_industry_full_workflow_review_reuse_and_tenant_isolation(client,monkeypatch):
    monkeypatch.setattr(industry,'design_plan',lambda *_:plan())
    owner=auth(client,'owner');batch=upload(client,owner)
    draft=client.post(f'/api/v1/imports/{batch}/industry-plans',headers=owner,json={'consent_structure':True}).json()
    endpoint=f'/api/v1/industry-plans/{draft["id"]}'
    assert client.post(endpoint+'/runs',headers=owner,json={'batch_id':batch}).status_code==409
    assert client.post(endpoint+'/approve',headers=auth(client,'other'),json={'plan':draft['plan'],'expected_hash':draft['content_hash'],'confirmation_notes':'每行一张工单，金额元工时小时'}).status_code==404
    approval=client.post(endpoint+'/approve',headers=owner,json={'plan':draft['plan'],'expected_hash':draft['content_hash'],'confirmation_notes':'每行一张工单，金额元工时小时'})
    assert approval.status_code==200,approval.text
    assert client.post(endpoint+'/approve',headers=owner,json={'plan':draft['plan'],'expected_hash':draft['content_hash'],'confirmation_notes':'不能重复确认口径'}).status_code==409
    run=client.post(endpoint+'/runs',headers=owner,json={'batch_id':batch})
    assert run.status_code==200,run.text
    result=run.json()
    assert result['metrics'][0]['groups'][0]['value']=='50'
    assert client.get('/api/v1/industry-results',params={'dataset':result['dataset']},headers=owner).json()['available']
    assert client.get('/api/v1/industry-results',params={'dataset':result['dataset']},headers=auth(client,'other')).json()=={'available':False}
    assert client.get('/api/v1/industry-plans',headers=auth(client,'employee')).status_code==403
    second=upload(client,owner,'new.csv','日期,维修类型,收费,工时\n2026-12-01,A,600,2'.encode())
    assert client.post(endpoint+'/runs',headers=owner,json={'batch_id':second}).json()['metrics'][0]['groups'][0]['value']=='300'
    changed=upload(client,owner,'changed.csv','日期,另一行业字段\n2026-12-01,A'.encode())
    assert client.post(endpoint+'/runs',headers=owner,json={'batch_id':changed}).status_code==422


def test_industry_consent_and_model_failure(client,monkeypatch):
    owner=auth(client,'owner');batch=upload(client,owner)
    assert client.post(f'/api/v1/imports/{batch}/industry-plans',headers=owner,json={'consent_structure':False}).status_code==422
    def fail(*_): raise ValueError('invalid model result')
    monkeypatch.setattr(industry,'design_plan',fail)
    assert client.post(f'/api/v1/imports/{batch}/industry-plans',headers=owner,json={'consent_structure':True}).status_code==502
    assert client.get('/api/v1/industry-plans',headers=owner).json()['items']==[]


def test_offline_industry_recommendations(client, monkeypatch):
    monkeypatch.setattr(industry, 'design_plan', lambda *_: pytest.fail('unexpected external call'))
    owner = auth(client, 'owner')
    batch = upload(client, owner, content='日期,维修类型,收费（元）,工时,手机号\n2026-01-01,A,100,1,123456'.encode())
    url = f'/api/v1/imports/{batch}/local-industry-plans'
    assert client.post(url, headers=auth(client,'employee')).status_code == 403
    assert client.post(url, headers=auth(client,'other')).status_code == 404
    draft = client.post(url, headers=owner).json()
    assert draft['status'] == 'draft'
    plan = draft['plan']
    assert plan['industry'] == '维修服务' and plan['date_field'] == 'f1'
    assert [m['numerator'] for m in plan['metrics']] == [None, None, 'f3']
    assert plan['metrics'][1]['group_by'] == 'f2'
    assert plan['fields'][-1]['kind'] == 'text'


def test_unknown_headers_and_multiple_units():
    for names in [('编号', '联系方式'), ('生产量（件）', '投入量（件）', '单位')]:
        draft = industry.local_plan({'fields': [
            dict(column=i, source_name=name, non_empty=1, numeric_count=1, date_count=0)
            for i, name in enumerate(names, 1)]})
        assert [m.operation for m in draft.metrics] == ['count']
