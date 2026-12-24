from test_app import client,auth
from app.database import connect


def test_approval_is_atomic_and_idempotent(client,tmp_path):
    staff,owner=auth(client,'employee'),auth(client,'owner')
    base='/api/v1'
    def proposal(csv,field):
        batch=client.post(base+'/imports/preview',headers=staff,files={'file':('input.csv',csv.encode())}).json()['id']
        res=client.post(base+'/imports/'+batch+'/mapping-proposals',headers=staff,json={
            'mappings':[{'column':1,'target':'employee_name'},{'column':2,'target':field}],'notes':'review'})
        res.raise_for_status()
        return base+'/mapping-proposals/'+res.json()['id'],{'content_hash':res.json()['content_hash'],'publish':True}
    path,body=proposal('员工,成交额\nA,invalid','order_amount')
    assert client.post(path+'/approve',headers=staff,json=body).status_code==403
    assert client.post(path+'/approve',headers=owner,json=body).status_code==422
    with connect(tmp_path) as db:
        assert db.execute('select status from mapping_proposals').fetchone()[0]=='pending'
        for table in ('committed_batches','field_templates'):
            assert not db.execute('select 1 from '+table).fetchone()
    assert client.post(path+'/return',headers=owner).status_code==200
    assert client.post(path+'/approve',headers=owner,json=body).status_code==409
    for field,profile in [('order_amount','sales'),('inbound_quantity','production'),('purchase_amount','purchase')]:
        path,body=proposal('员工,'+field+'\nA,120',field)
        for duplicate in (False,True):
            published=client.post(path+'/approve',headers=owner,json=body)
            assert published.status_code==200,published.text
            assert published.json()['duplicate']==duplicate
        view=client.get(base+'/dashboard/summary?profile=auto',headers=owner).json()
        assert view['profile']==profile
        assert view['metrics']['records']==1
    assert view['purchase']['total']=='120.00'
    with connect(tmp_path) as db:
        assert db.execute('select count(*) from committed_batches').fetchone()[0]==3


def test_unknown_sheet_can_publish_explicit_record_count_only(client):
    staff, owner, other = auth(client, 'employee'), auth(client, 'owner'), auth(client, 'other')
    base = '/api/v1'
    data = '项目名称,完成状态\n项目甲,进行中\n项目乙,已完成'.encode()
    upload = client.post(base+'/imports/preview',headers=staff,files={'file':('projects.csv',data)})
    assert upload.status_code == 200, upload.text
    batch = upload.json()['id']
    path = base+'/imports/'+batch+'/mapping-proposals'
    body = {'notes':'基础记录统计','mappings':[{'column':1,'target':None},{'column':2,'target':None}]}
    assert client.post(path,headers=staff,json=body).status_code == 422
    proposal = client.post(path,headers=staff,json={**body,'record_count_only':True})
    assert proposal.status_code==200, proposal.text
    p = proposal.json()
    approve = base+'/mapping-proposals/'+p['id']+'/approve'
    approval = {'content_hash':p['content_hash'],'publish':True}
    assert client.post(approve,headers=staff,json=approval).status_code==403
    assert client.post(approve,headers=other,json=approval).status_code==404
    result=client.post(approve,headers=owner,json=approval)
    assert result.status_code==200, result.text
    assert result.json()['profile']=='generic'
    dash=client.get(base+'/dashboard/summary?profile=auto',headers=owner).json()
    assert dash['profile']=='generic' and dash['metrics']['records']==2
    assert dash['metrics']['order_amount'] is None and dash['trend']==[]
    assert client.get(base+'/dashboard/summary?profile=auto',headers=other).json()['metrics']['records']==0
