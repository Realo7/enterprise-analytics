import io
import json
from decimal import Decimal

import pytest
from openpyxl import Workbook

from app.documents import auto_spec,parse_document,ParseSpec
from app.imports import preview_file
from app.industry import IndustryPlan
from app.sheet_math import resolve_formulas
from test_app import client,auth


def workbook(bill='RK-001',date='2026-12-01',quantities=(2,3),bad_amount=False):
    book=Workbook();s=book.active
    s.merge_cells('A1:I1');s['A1']='虚构仓库进货单'
    s.merge_cells('A2:C2');s['A2']='单号：'+bill
    s.merge_cells('D2:F2');s['D2']='进货日期：'+date
    s.merge_cells('A3:D3');s['A3']='供应商：示例供应商'
    s.merge_cells('E3:I3');s['E3']='入库仓库：示例仓库'
    s.append([])
    s.append(['序号','类别','商品名称','规格','单位','数量','进货单价（元）','金额（元）','备注'])
    for index,quantity in enumerate(quantities,1):
        row=index+5;s.append([index,'办公','商品'+str(index),'A','箱' if index==1 else '个',quantity,10,f'=F{row}*G{row}',''])
    end=5+len(quantities);total=end+1
    s.cell(total,1,'合 计');s.cell(total,8,f'=SUM(H6:H{end})')
    s.cell(total+1,1,'运费（元）');s.cell(total+1,8,5)
    s.cell(total+2,1,'应付总额（元）');s.cell(total+2,8,f'=H{total}+H{total+1}')
    s.cell(total+3,1,'备注');s.cell(total+3,3,'虚构测试，不是明细')
    s.cell(total+5,1,'供货方签字：')
    if bad_amount:s['H6']=999
    out=io.BytesIO();book.save(out);return out.getvalue()


def parse(data):
    preview=preview_file('test.xlsx',data,capture_grid=True)
    spec=auto_spec(preview['_grid'],preview['_merges'])
    return parse_document(preview['_grid'],preview['_merges'],spec)


def test_document_public_details_totals_formulas_and_units():
    result=parse(workbook())
    assert result['header_start']==5 and result['row_count']==2
    assert result['public_fields']['单号']=='RK-001'
    assert result['public_fields']['业务日期']=='2026-12-01'
    index=next(field['column']-1 for field in result['fields'] if field['source_name']=='单据_单号')
    assert all(row['values'][index]=='RK-001' for row in result['records'])
    assert result['totals']=={'subtotal':'50.00','freight':'5.00','payable':'55.00','detail_amount':'50.00','calculated_payable':'55.00'}
    assert result['quantity_by_unit']=={'箱':'2','个':'3'}
    assert not result['quality']['blocking'] and result['quality']['resolved_formulas']==4


def test_multirow_merged_headers_and_explicit_carry():
    grid=[['示例'],['日期：2026-12-01'],[''],['序号','商品信息','','数量','结算','','单位'],['','名称','规格','','单价','金额',''],
          ['1','商品A','S','2','10','20','个'],['2','商品B','','3','10','30','个'],['合计','','','','','50','']]
    merges=[[4,5,1,1],[4,4,2,3],[4,5,4,4],[4,4,5,6],[4,5,7,7]]
    spec=auto_spec(grid,merges);assert spec.header_start==4 and spec.header_rows==2
    result=parse_document(grid,merges,spec)
    assert result['row_count']==2 and result['records'][1]['values'][2]==''
    spec.carry_columns=[3];result=parse_document(grid,merges,spec)
    assert result['records'][1]['values'][2]=='S'


def test_formula_rejects_code_external_refs_cycles_and_division_zero():
    for formula in ["=__import__('os').system('echo unsafe')",'=SUM(A1:A1)','=1/0',"='Other Sheet'!A1",'=2**100000', '=A1']:
        result,quality=resolve_formulas([[formula]])
        assert result==[['']] and len(quality['formula_errors'])==1
    values,quality=resolve_formulas([['2','3','=A1*B1+SUM(A1:B1)']])
    assert values[0][2]=='11' and not quality['formula_errors']


def prepare(client,owner,data=None):
    upload=client.post('/api/v1/imports/preview',headers=owner,files={'file':('receipt.xlsx',data or workbook())}).json()
    response=client.post(f'/api/v1/imports/{upload["id"]}/document-reviews',headers=owner,json={})
    assert response.status_code==200,response.text
    draft=response.json()
    approved=client.post(f'/api/v1/document-reviews/{draft["id"]}/approve',headers=owner,json={'content_hash':draft['content_hash'],'notes':'已核对单号日期、明细、结算和分单位数量'})
    assert approved.status_code==200,approved.text
    return upload['id'],approved.json()


def plan_for(fields,quantity_group=True,scale=False):
    definitions=[]
    for field in fields:
        name=field['source_name'];kind='date' if name=='单据_业务日期' else 'number' if name=='序号' or any(word in name for word in ('数量','单价','金额')) else 'category'
        unit='元' if ('单价' in name or '金额' in name) else ''
        definitions.append({'id':'f'+str(field['column']),'column':field['column'],'label':name,'kind':kind,'unit':unit,
                            **({'source_unit':'万元','scale':'10000'} if scale and '金额' in name else {})})
    ids={field['label']:field['id'] for field in definitions}
    return IndustryPlan.model_validate({'industry':'示例采购','fields':definitions,'date_field':ids.get('单据_业务日期'),'questions':[],
        'business_key_fields':[ids['单据_单号'],ids['序号']],
        'metrics':[{'id':'m1','label':'采购金额','operation':'sum','numerator':ids['金额（元）'],'denominator':None,'group_by':None,'unit':'元','description':'仅统计商品明细金额，不重复加合计或应付'},
                   {'id':'m2','label':'商品数量','operation':'sum','numerator':ids['数量'],'denominator':None,'group_by':ids['单位'] if quantity_group else None,'unit':'原表单位','description':'按计量单位统计'}]})


def design(client,owner,batch,review,monkeypatch,quantity_group=True,scale=False):
    monkeypatch.setattr('app.industry.design_plan',lambda metadata,context:plan_for(review['body']['fields'],quantity_group,scale))
    draft=client.post(f'/api/v1/imports/{batch}/industry-plans',headers=owner,json={'consent_structure':True}).json()
    response=client.post(f'/api/v1/industry-plans/{draft["id"]}/approve',headers=owner,json={'expected_hash':draft['content_hash'],'plan':draft['plan'],'confirmation_notes':'每行一项商品，金额元；数量按单位分组；单号和序号作为业务键'})
    assert response.status_code==200,response.text
    return response.json()


def commit(client,owner,plan,batch,review,mode='append'):
    body={'batch_id':batch,'review_id':review['id'],'review_hash':review['content_hash'],'mode':mode}
    preview=client.post(f'/api/v1/industry-plans/{plan["id"]}/commits',headers=owner,json={**body,'dry_run':True})
    assert preview.status_code==200,preview.text
    if preview.json()['blocked']:return preview
    result=client.post(f'/api/v1/industry-plans/{plan["id"]}/commits',headers=owner,json={**body,'expected_revision':preview.json()['expected_revision']})
    assert result.status_code==200,result.text
    return result


def test_formal_commit_reuse_duplicates_conflicts_snapshot_and_history(client,monkeypatch):
    owner=auth(client,'owner');batch,review=prepare(client,owner);plan=design(client,owner,batch,review,monkeypatch)
    first=commit(client,owner,plan,batch,review).json();assert first['result']['row_count']==2 and first['result']['metrics'][0]['value']=='50'
    assert commit(client,owner,plan,batch,review).json()['duplicate']
    batch2,review2=prepare(client,owner,workbook('RK-002',date='2026-12-02',quantities=(4,5)))
    second=commit(client,owner,plan,batch2,review2).json();assert second['result']['row_count']==4 and second['result']['metrics'][0]['value']=='140'
    assert client.get('/api/v1/industry-results',headers=owner,params={'dataset':plan['dataset'],'start':'2026-12-02','end':'2026-12-02'}).json()['metrics'][0]['value']=='90'
    changed,changed_review=prepare(client,owner,workbook('RK-002',date='2026-12-02',quantities=(9,9)))
    blocked=commit(client,owner,plan,changed,changed_review).json();assert blocked['blocked']
    replaced=commit(client,owner,plan,changed,changed_review,'snapshot').json();assert replaced['result']['row_count']==2 and replaced['replaced_batches']==2
    history=client.get('/api/v1/industry-data/history',headers=owner,params={'dataset':plan['dataset']}).json()['items']
    assert len(history)==3 and sum(item['active'] for item in history)==1
    assert client.get('/api/v1/industry-data/history',headers=auth(client,'employee'),params={'dataset':plan['dataset']}).status_code==403
    assert not client.get('/api/v1/industry-results',headers=auth(client,'other'),params={'dataset':plan['dataset']}).json()['available']


def test_template_reuse_never_copies_old_public_values_or_fixed_end(client):
    owner=auth(client,'owner');batch,review=prepare(client,owner)
    new=client.post('/api/v1/imports/preview',headers=owner,files={'file':('new.xlsx',workbook('RK-NEW','2026-12-03',(1,2,3)))}).json()
    result=client.post(f'/api/v1/imports/{new["id"]}/document-reviews',headers=owner,json={'template_id':review['id']})
    assert result.status_code==200,result.text
    body=result.json()['body'];assert body['row_count']==3 and body['public_fields']['单号']=='RK-NEW' and body['public_fields']['业务日期']=='2026-12-03'
    assert body['spec']['excluded_rows']==[] and body['spec']['cell_overrides']=={}
    assert client.post(f'/api/v1/imports/{batch}/document-reviews',headers=auth(client,'other'),json={'template_id':review['id']}).status_code==404


def test_amount_mismatch_blocks_confirmation_and_cell_fix_creates_version(client):
    owner=auth(client,'owner')
    batch=client.post('/api/v1/imports/preview',headers=owner,files={'file':('bad.xlsx',workbook(bad_amount=True))}).json()['id']
    draft=client.post(f'/api/v1/imports/{batch}/document-reviews',headers=owner,json={}).json()
    assert draft['body']['quality']['blocking']
    assert client.post(f'/api/v1/document-reviews/{draft["id"]}/approve',headers=owner,json={'content_hash':draft['content_hash'],'notes':'不能跳过金额错误'}).status_code==422
    spec=draft['body']['spec'];spec['cell_overrides']={'H6':'20'}
    fixed=client.post(f'/api/v1/imports/{batch}/document-reviews',headers=owner,json={'spec':spec}).json()
    assert fixed['id']!=draft['id'] and not fixed['body']['quality']['blocking']
    assert fixed['body']['totals']['detail_amount']=='50.00'


def test_unit_guard_conversion_and_versioned_agreement(client,monkeypatch):
    owner=auth(client,'owner');batch,review=prepare(client,owner)
    bad_plan=design(client,owner,batch,review,monkeypatch,quantity_group=False)
    assert commit(client,owner,bad_plan,batch,review).json()['blocked']
    plan=design(client,owner,batch,review,monkeypatch,scale=True)
    result=commit(client,owner,plan,batch,review).json()
    assert result['result']['metrics'][0]['value']=='500000'
    clone=client.post(f'/api/v1/industry-plans/{plan["id"]}/versions',headers=owner).json();assert clone['version']==2
    draft=next(item for item in client.get('/api/v1/industry-plans',headers=owner).json()['items'] if item['id']==clone['id'])
    draft['plan']['industry']='<script>alert(1)</script>'
    approve=client.post(f'/api/v1/industry-plans/{clone["id"]}/approve',headers=owner,json={'expected_hash':draft['content_hash'],'plan':draft['plan'],'confirmation_notes':'新版口径，保留原版历史'})
    assert approve.status_code==200,approve.text
    assert client.post(f'/api/v1/industry-plans/{clone["id"]}/commits',headers=owner,json={'batch_id':batch,'review_id':review['id'],'review_hash':review['content_hash'],'dry_run':True}).status_code==409
    export=client.get(f'/api/v1/industry-plans/{clone["id"]}/agreement',headers=owner)
    assert export.status_code==200 and 'attachment' in export.headers['content-disposition']
    assert '<script>' not in export.text and '&lt;script&gt;' in export.text
    assert client.get(f'/api/v1/industry-plans/{plan["id"]}/agreement',headers=auth(client,'other')).status_code==404


def test_standard_mapping_uses_frozen_prepared_records(client):
    owner=auth(client,'owner');batch,review=prepare(client,owner)
    prepared=client.get(f'/api/v1/imports/{batch}/prepared',headers=owner).json()
    mappings=[{'column':field['column'],'target':'order_amount' if field['source_name']=='金额（元）' else field['target']} for field in prepared['preview']['fields']]
    proposal=client.post(f'/api/v1/imports/{batch}/mapping-proposals',headers=owner,json={'mappings':mappings,'notes':'仅商品明细金额，不计底部合计','preparation_id':review['id']}).json()
    assert client.post(f'/api/v1/mapping-proposals/{proposal["id"]}/approve',headers=owner,json={'content_hash':proposal['content_hash']}).status_code==200
    result=client.post(f'/api/v1/imports/{batch}/commit',headers=owner,json={'proposal_id':proposal['id'],'content_hash':proposal['content_hash']})
    assert result.status_code==200,result.text
    summary=client.get('/api/v1/dashboard/summary',headers=owner).json()
    assert summary['metrics']['records']==2 and summary['metrics']['order_amount']=='50.00'


def test_manual_range_and_exclusion_are_not_mistaken_for_full_invoice_total():
    data=preview_file('receipt.xlsx',workbook(),capture_grid=True)
    spec=auto_spec(data['_grid'],data['_merges']);spec.excluded_rows=[6]
    result=parse_document(data['_grid'],data['_merges'],spec)
    assert result['row_count']==1 and result['totals']['detail_amount']=='30.00'
    assert result['totals']['subtotal']=='50.00'
    assert not result['quality']['full_document_reconciliation'] and not result['quality']['blocking']


def test_cleaning_reject_or_explicit_skip_is_deterministic():
    from app.industry_store import clean_records
    prepared=parse(workbook());plan=plan_for(prepared['fields'])
    records=json.loads(json.dumps(prepared['records']));records[0]['values'][5]='not-a-number'
    cleaned,quality=clean_records(plan,records)
    assert len(cleaned)==2 and quality['issues'] and quality['skipped_invalid_rows']==0
    plan.missing_policy='skip_row';cleaned,quality=clean_records(plan,records)
    assert len(cleaned)==1 and quality['skipped_invalid_rows']==1


def test_commit_requires_current_dataset_revision_and_approved_parse(client,monkeypatch):
    owner=auth(client,'owner');batch,review=prepare(client,owner);plan=design(client,owner,batch,review,monkeypatch)
    body={'batch_id':batch,'review_id':review['id'],'review_hash':review['content_hash']}
    assert client.post(f'/api/v1/industry-plans/{plan["id"]}/commits',headers=owner,json=body).status_code==409
    assert client.post(f'/api/v1/industry-plans/{plan["id"]}/commits',headers=auth(client,'employee'),json={**body,'dry_run':True}).status_code==403
    assert client.post(f'/api/v1/industry-plans/{plan["id"]}/commits',headers=auth(client,'other'),json={**body,'dry_run':True}).status_code==404


def test_preparation_changes_require_new_version_and_old_plan_stays_frozen(client,monkeypatch):
    owner=auth(client,'owner');batch,review=prepare(client,owner);plan=design(client,owner,batch,review,monkeypatch)
    spec=review['body']['spec'];spec['cell_overrides']={'F6':'4'};spec['carry_columns']=[2]
    modified=client.post(f'/api/v1/imports/{batch}/document-reviews',headers=owner,json={'spec':spec}).json()
    confirmed=client.post(f'/api/v1/document-reviews/{modified["id"]}/approve',headers=owner,json={'content_hash':modified['content_hash'],'notes':'确认新范围和向下填充策略，保留原版'}).json()
    assert confirmed['body']['totals']['detail_amount']=='70.00'
    old=client.post(f'/api/v1/industry-plans/{plan["id"]}/runs',headers=owner,json={'batch_id':batch}).json()
    assert old['metrics'][0]['value']=='50'
    assert client.post(f'/api/v1/industry-plans/{plan["id"]}/commits',headers=owner,json={'batch_id':batch,'review_id':confirmed['id'],'review_hash':confirmed['content_hash'],'dry_run':True}).status_code==409
    new=client.post(f'/api/v1/industry-plans/{plan["id"]}/versions',headers=owner,json={'review_id':confirmed['id']}).json()
    draft=next(item for item in client.get('/api/v1/industry-plans',headers=owner).json()['items'] if item['id']==new['id'])
    assert draft['preparation']['review_id']==confirmed['id']


def test_document_export_and_formula_csv_protection(client):
    owner=auth(client,'owner');batch,review=prepare(client,owner)
    response=client.get(f'/api/v1/document-reviews/{review["id"]}/export',headers=owner)
    assert response.status_code==200 and response.content.startswith(b'\xef\xbb\xbf')
    import csv
    rows=list(csv.reader(io.StringIO(response.content.decode('utf-8-sig'))))
    assert len(rows)==3 and '单据_单号' in rows[0]
    assert client.get(f'/api/v1/document-reviews/{review["id"]}/export',headers=auth(client,'other')).status_code==404
    assert client.get(f'/api/v1/document-reviews/{review["id"]}/export',headers=auth(client,'employee')).status_code==403


def test_document_source_cannot_bypass_preparation_in_standard_mapping(client):
    owner=auth(client,'owner')
    upload=client.post('/api/v1/imports/preview',headers=owner,files={'file':('receipt.xlsx',workbook())}).json()
    assert upload['preview']['document_candidate']
    mappings=[{'column':field['column'],'target':'order_amount' if field['column']==8 else None} for field in upload['preview']['fields']]
    assert client.post(f'/api/v1/imports/{upload["id"]}/mapping-proposals',headers=owner,json={'mappings':mappings,'notes':'不可直接混入合计'}).status_code==409


def test_missing_amount_requires_explicit_derivation_and_preserves_provenance():
    data=preview_file('receipt.xlsx',workbook(),capture_grid=True)
    grid=data['_grid'];grid[5][7]='';grid[7][7]='50';grid[9][7]='55'
    spec=auto_spec(grid,data['_merges'])
    assert parse_document(grid,data['_merges'],spec)['quality']['blocking']
    spec.derive_missing_amount=True;result=parse_document(grid,data['_merges'],spec)
    assert not result['quality']['blocking'] and result['totals']['detail_amount']=='50.00'
    assert result['derived_cells']==[{'row':6,'column':8,'rule':'数量×单价'}]


def test_industry_report_limit_is_explicit_until_next_stage(client):
    from test_operating_reports import report_body
    owner=auth(client,'owner')
    result=client.post('/api/v1/reports',headers=owner,json={**report_body(),'dataset':'ai-demo'})
    assert result.status_code==422 and '下一阶段' in result.text


def test_snapshot_reapply_after_later_append_replaces_all_active_batches(client,monkeypatch):
    owner=auth(client,'owner');batch,review=prepare(client,owner);plan=design(client,owner,batch,review,monkeypatch)
    assert commit(client,owner,plan,batch,review,'snapshot').json()['result']['row_count']==2
    new,new_review=prepare(client,owner,workbook('RK-LATER',quantities=(1,1)))
    assert commit(client,owner,plan,new,new_review).json()['result']['row_count']==4
    reapplied=commit(client,owner,plan,batch,review,'snapshot').json()
    assert not reapplied['duplicate'] and reapplied['replaced_batches']==2 and reapplied['result']['row_count']==2


def test_missing_unit_column_requires_explicit_quantity_unit():
    from app.industry_store import check_units
    prepared=parse(workbook());plan=plan_for(prepared['fields'])
    fields=[field for field in prepared['fields'] if field['source_name']!='单位']
    assert check_units(plan,fields,prepared['records'])
    quantity=next(field for field in plan.fields if field.label=='数量');quantity.unit='件'
    assert not check_units(plan,fields,prepared['records'])
