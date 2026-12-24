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
