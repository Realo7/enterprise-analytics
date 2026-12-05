import io
import json

from openpyxl import Workbook

from app.imports import preview_file
from app.analytics import summarize, fact_pack
from app.database import connect
from app.reports import render_report
from test_app import client, auth


HEADERS = ['序号','日期','单据编号','生产厂家','物料名称','规格型号','入库数量','出库数量','生产部门','员工姓名','损耗数量','损耗率']


def fictional_workbook():
    book=Workbook(); sheet=book.active
    sheet.append(HEADERS)
    sheet.append([1,45659,'test-1','示例厂家','示例物料','A',100,98,'示例部门','示例员工',2,.02])
    out=io.BytesIO();book.save(out);return out.getvalue()


def test_unformatted_excel_dates_and_production_fields():
    result=preview_file('test.xlsx',fictional_workbook())
    assert result['sample_rows'][0]['values'][1]=='2025-01-02'
    assert result['fields'][2]['target']=='business_id'
    assert result['fields'][6]['target']=='inbound_quantity'
    assert result['fields'][10]['target']=='loss_quantity'
    assert result['fields'][11]['target']=='loss_rate'


def test_mixed_materials_have_separate_quantities_and_unweighted_rates():
    records=[{'values':{'business_date':'2025-01-02','material_name':'A','specification':'S','department':'D',
                       'inbound_quantity':'100','loss_quantity':'2','outbound_quantity':'98','loss_rate':'.02'}},
             {'values':{'business_date':'2025-01-03','material_name':'B','specification':'S','department':'D',
                       'inbound_quantity':'1000','loss_quantity':'40','outbound_quantity':'960','loss_rate':'.04'}}]
    rows=[{'batch_id':'b','commit_hash':'h','created_at':'now','proposal_id':'p','records':json.dumps(records)}]
    all_data=summarize(rows)['production']
    assert all_data['metrics']['avg_loss_rate']=='3.00'
    assert all_data['metrics']['loss_quantity'] is None
    assert all_data['groups']['departments'][0]['records']==2
    single=summarize(rows,material='A')['production']
    assert single['metrics']['loss_quantity']=='2.00'
    pack=fact_pack(rows,'2025-01-01','2025-01-31','production')
    assert pack['facts'][1]['id']=='avg_loss_rate'
    assert pack['facts'][1]['value']=='3.00'
    assert '3.00%' in render_report(pack,[],'daily')['blocks'][0]['items'][1]['text']
    assert summarize(rows,'2026-01-01','2026-01-31')['production']['available']


def test_production_file_normal_upload_to_dashboard(client):
    owner=auth(client,'owner')
    upload=client.post('/api/v1/imports/preview',headers=owner,files={'file':('test.xlsx',fictional_workbook())}).json()
    proposal=client.post(f'/api/v1/imports/{upload["id"]}/mapping-proposals',headers=owner,json={
        'mappings':[{'column':f['column'],'target':f['target']} for f in upload['preview']['fields']], 'notes':'虚构生产数据，数量沿用单据单位'}).json()
    assert client.post(f'/api/v1/mapping-proposals/{proposal["id"]}/approve',headers=owner,json={'content_hash':proposal['content_hash']}).status_code==200
    body={'proposal_id':proposal['id'],'content_hash':proposal['content_hash'],'business_key_fields':['business_id']}
    result=client.post(f'/api/v1/imports/{upload["id"]}/commit',headers=owner,json=body)
    assert result.status_code==200,result.text
    summary=client.get('/api/v1/dashboard/summary?start=2025-01-01&end=2025-01-31',headers=owner).json()
    assert summary['production']['metrics']['avg_loss_rate']=='2.00'
    assert summary['metrics']['records']==1


def test_production_layout_persists_and_is_owner_only(client):
    owner=auth(client,'owner')
    layout=client.get('/api/v1/dashboard/layout?profile=production',headers=owner).json()
    assert len(layout['cards'])==6
    assert layout['cards'][0]['metric']=='avg_loss_rate'
    saved=client.put('/api/v1/dashboard/layout',headers=owner,json={**layout,'cards':list(reversed(layout['cards']))})
    assert saved.status_code==200
    assert client.get('/api/v1/dashboard/layout?profile=production',headers=owner).json()['cards']==list(reversed(layout['cards']))
    assert client.get('/api/v1/dashboard/layout?profile=production',headers=auth(client,'employee')).status_code==403
    assert client.get('/api/v1/dashboard/layout?profile=production',headers=auth(client,'other')).json()['version']==0


def test_legacy_committed_preview_gets_new_review_version(client, tmp_path):
    owner=auth(client,'owner')
    data=fictional_workbook()
    upload=client.post('/api/v1/imports/preview',headers=owner,files={'file':('test.xlsx',data)}).json()
    proposal=client.post(f'/api/v1/imports/{upload["id"]}/mapping-proposals',headers=owner,json={
        'mappings':[{'column':f['column'],'target':f['target']} for f in upload['preview']['fields']], 'notes':'QA'}).json()
    client.post(f'/api/v1/mapping-proposals/{proposal["id"]}/approve',headers=owner,json={'content_hash':proposal['content_hash']})
    assert client.post(f'/api/v1/imports/{upload["id"]}/commit',headers=owner,json={'proposal_id':proposal['id'],'content_hash':proposal['content_hash']}).status_code==200
    root=tmp_path
    with connect(root) as db:
        before=db.execute('SELECT records FROM committed_batches WHERE batch_id=?',(upload['id'],)).fetchone()['records']
        legacy=upload['preview']
        legacy['fields'][6]['target']=None
        db.execute('UPDATE imports SET preview=? WHERE id=?',(json.dumps(legacy),upload['id']))
    again=client.post('/api/v1/imports/preview',headers=owner,files={'file':('test.xlsx',data)}).json()
    assert again['id']!=upload['id']
    assert again['preview']['fields'][6]['target']=='inbound_quantity'
    with connect(root) as db:
        assert db.execute('SELECT records FROM committed_batches WHERE batch_id=?',(upload['id'],)).fetchone()['records']==before
